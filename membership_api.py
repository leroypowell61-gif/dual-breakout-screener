import os
import secrets
import logging
from urllib.parse import urlencode

import httpx
import stripe
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, JSONResponse, HTMLResponse
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("snowman_membership")

app = FastAPI(title="Snowman Shark Membership API")

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
DISCORD_PRICE = os.getenv("STRIPE_DISCORD_PRICE_ID", "")
VIP_PRICE = os.getenv("STRIPE_VIP_PRICE_ID") or os.getenv("STRIPE_PRICE_ID", "")

CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI", "")
BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "")
GUILD_ID = os.getenv("DISCORD_GUILD_ID", "")
MEMBER_ROLE = os.getenv("DISCORD_MEMBER_ROLE_ID", "")
VIP_ROLE = os.getenv("DISCORD_VIP_ROLE_ID", "")
FAMILY_ROLE = os.getenv("DISCORD_FAMILY_ROLE_ID", "")
OWNER_DISCORD_ID = os.getenv("OWNER_DISCORD_ID", "").strip()
# Only the first six comma-separated Discord IDs are authorized as family.
FAMILY_DISCORD_IDS = tuple(
    value.strip()
    for value in os.getenv("FAMILY_DISCORD_IDS", "").split(",")
    if value.strip()
)[:6]

SIGNING_SECRET = os.getenv("APP_SIGNING_SECRET", "")
SCREENER_APP_URL = os.getenv("SCREENER_APP_URL", "").rstrip("/")
SCREENER_REDIRECT_URI = os.getenv("DISCORD_SCREENER_REDIRECT_URI", "")

if STRIPE_SECRET_KEY:
    stripe.api_key = STRIPE_SECRET_KEY


def serializer():
    if not SIGNING_SECRET:
        raise RuntimeError("Missing APP_SIGNING_SECRET")
    return URLSafeTimedSerializer(SIGNING_SECRET, salt="discord-oauth")


def screener_serializer():
    if not SIGNING_SECRET:
        raise RuntimeError("Missing APP_SIGNING_SECRET")
    return URLSafeTimedSerializer(
        SIGNING_SECRET,
        salt="snowman-screener-session"
    )


def configured(*values):
    return all(values)


def stripe_object_to_dict(obj):
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    raise TypeError(f"Unexpected Stripe object: {type(obj).__name__}")


def screener_has_vip_access(discord_id):
    """Only active or trialing $29.99 VIP subscriptions qualify."""
    if not STRIPE_SECRET_KEY:
        raise RuntimeError("Stripe is not configured")

    for status in ("active", "trialing"):
        query = (
            f"metadata['discord_user_id']:'{discord_id}' "
            f"AND metadata['plan']:'vip' AND status:'{status}'"
        )
        matches = stripe.Subscription.search(query=query, limit=100)

        for subscription in matches.data:
            item = stripe_object_to_dict(subscription)
            metadata = item.get("metadata") or {}
            if (
                str(metadata.get("discord_user_id")) == str(discord_id)
                and metadata.get("plan") == "vip"
                and item.get("status") == status
            ):
                return True
    return False


@app.get("/")
def health():
    return {"service": "Snowman Shark Membership", "status": "running"}


# ============================================================
# EXISTING SUBSCRIPTION CHECKOUT — UNCHANGED
# ============================================================

@app.get("/start")
def start(plan: str):
    if plan not in ("discord", "vip"):
        raise HTTPException(400, "Invalid membership plan")

    price = DISCORD_PRICE if plan == "discord" else VIP_PRICE
    if not configured(
        STRIPE_SECRET_KEY, price, CLIENT_ID, REDIRECT_URI, SIGNING_SECRET
    ):
        raise HTTPException(503, "Membership service is not configured")

    state = serializer().dumps({
        "plan": plan,
        "nonce": secrets.token_urlsafe(24)
    })
    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "identify",
        "state": state
    }
    return RedirectResponse(
        "https://discord.com/oauth2/authorize?" + urlencode(params)
    )


@app.get("/discord/callback")
async def discord_callback(code: str, state: str):
    try:
        data = serializer().loads(state, max_age=600)
    except (BadSignature, SignatureExpired, RuntimeError):
        raise HTTPException(400, "Sign-in expired. Please try again.")

    plan = data.get("plan")
    if plan not in ("discord", "vip"):
        raise HTTPException(400, "Invalid plan")

    price = DISCORD_PRICE if plan == "discord" else VIP_PRICE

    async with httpx.AsyncClient(timeout=20) as client:
        token = await client.post(
            "https://discord.com/api/oauth2/token",
            data={
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"}
        )
        if token.status_code != 200:
            logger.error("Discord OAuth token failed: HTTP %s", token.status_code)
            raise HTTPException(400, "Discord sign-in failed")

        access_token = token.json()["access_token"]
        user = await client.get(
            "https://discord.com/api/users/@me",
            headers={"Authorization": f"Bearer {access_token}"}
        )
        if user.status_code != 200:
            raise HTTPException(400, "Could not verify Discord account")

        discord_id = str(user.json()["id"])
        member = await client.get(
            f"https://discord.com/api/v10/guilds/{GUILD_ID}/members/{discord_id}",
            headers={"Authorization": f"Bot {BOT_TOKEN}"}
        )
        if member.status_code == 404:
            raise HTTPException(
                400,
                "Join the Snowman Shark Discord server before subscribing."
            )
        if member.status_code != 200:
            raise HTTPException(502, "Could not verify server membership")

    try:
        checkout = stripe.checkout.Session.create(
            mode="subscription",
            line_items=[{"price": price, "quantity": 1}],
            success_url=os.getenv("CHECKOUT_SUCCESS_URL"),
            cancel_url=os.getenv("CHECKOUT_CANCEL_URL"),
            client_reference_id=discord_id,
            metadata={"discord_user_id": discord_id, "plan": plan},
            subscription_data={
                "trial_period_days": 7,
                "metadata": {"discord_user_id": discord_id, "plan": plan}
            },
            allow_promotion_codes=True
        )
    except Exception:
        logger.exception("Stripe checkout creation failed")
        raise HTTPException(502, "Could not create checkout session")

    return RedirectResponse(checkout.url, status_code=303)


# ============================================================
# DISCORD ROLE AUTOMATION — EXISTING PAID ROLE LOGIC PRESERVED
# ============================================================

async def change_role(user_id, role_id, add):
    if not configured(BOT_TOKEN, GUILD_ID, role_id):
        raise RuntimeError("Discord role settings are incomplete")

    url = (
        f"https://discord.com/api/v10/guilds/{GUILD_ID}"
        f"/members/{user_id}/roles/{role_id}"
    )
    headers = {"Authorization": f"Bot {BOT_TOKEN}"}

    async with httpx.AsyncClient(timeout=20) as client:
        if add:
            response = await client.put(url, headers=headers)
        else:
            response = await client.delete(url, headers=headers)

    if response.status_code != 204:
        logger.error(
            "Discord role update failed. User=%s Role=%s Add=%s HTTP=%s",
            user_id, role_id, add, response.status_code
        )
        raise RuntimeError(
            f"Discord role update failed: HTTP {response.status_code}"
        )

    logger.info(
        "Discord role updated. User=%s Role=%s Add=%s",
        user_id, role_id, add
    )


async def sync_roles(user_id, plan):
    if plan == "vip":
        await change_role(user_id, VIP_ROLE, True)
        if MEMBER_ROLE:
            await change_role(user_id, MEMBER_ROLE, False)
    elif plan == "discord":
        await change_role(user_id, MEMBER_ROLE, True)
        if VIP_ROLE:
            await change_role(user_id, VIP_ROLE, False)
    else:
        if MEMBER_ROLE:
            await change_role(user_id, MEMBER_ROLE, False)
        if VIP_ROLE:
            await change_role(user_id, VIP_ROLE, False)


# ============================================================
# STRIPE WEBHOOK — EXISTING PAID SUBSCRIPTION BEHAVIOR PRESERVED
# ============================================================

@app.post("/stripe/webhook")
async def stripe_webhook(request: Request):
    if not configured(STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET):
        raise HTTPException(503, "Stripe webhook is not configured")

    payload = await request.body()
    signature = request.headers.get("stripe-signature")
    try:
        event = stripe.Webhook.construct_event(
            payload, signature, STRIPE_WEBHOOK_SECRET
        )
    except Exception:
        logger.exception("Stripe webhook signature verification failed")
        raise HTTPException(400, "Invalid Stripe signature")

    event_type = event["type"]
    obj = stripe_object_to_dict(event["data"]["object"])
    logger.info("Stripe webhook received: %s", event_type)

    try:
        if event_type in (
            "customer.subscription.created",
            "customer.subscription.updated"
        ):
            metadata = obj.get("metadata") or {}
            user_id = metadata.get("discord_user_id")
            plan = metadata.get("plan")
            status = obj.get("status")

            logger.info(
                "Subscription event: user=%s plan=%s status=%s",
                user_id, plan, status
            )
            if not user_id or plan not in ("discord", "vip"):
                logger.error("Subscription metadata missing or invalid")
                return JSONResponse({
                    "received": True,
                    "warning": "Missing or invalid subscription metadata"
                })

            if status in ("active", "trialing"):
                await sync_roles(str(user_id), plan)
            elif status in ("canceled", "unpaid", "incomplete_expired"):
                await sync_roles(str(user_id), None)

        elif event_type == "customer.subscription.deleted":
            metadata = obj.get("metadata") or {}
            user_id = metadata.get("discord_user_id")
            if user_id:
                await sync_roles(str(user_id), None)
            else:
                logger.error("Deleted subscription missing Discord user ID")
        # Failed invoices do not immediately remove roles.

    except Exception:
        logger.exception("Membership webhook processing failed")
        raise HTTPException(500, "Membership update failed; Stripe can retry")

    return JSONResponse({"received": True})


# ============================================================
# SCREENER DISCORD LOGIN — OWNER + FAMILY + VIP ENTITLEMENTS
# ============================================================

@app.get("/screener/start")
def screener_start():
    if not configured(
        CLIENT_ID, CLIENT_SECRET, SCREENER_REDIRECT_URI,
        SCREENER_APP_URL, SIGNING_SECRET
    ):
        raise HTTPException(503, "Screener login is not configured")

    state = serializer().dumps({
        "purpose": "screener",
        "nonce": secrets.token_urlsafe(24)
    })
    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": SCREENER_REDIRECT_URI,
        "response_type": "code",
        "scope": "identify",
        "state": state
    }
    return RedirectResponse(
        "https://discord.com/oauth2/authorize?" + urlencode(params)
    )


@app.get("/screener/callback")
async def screener_callback(code: str, state: str):
    # Stripe is deliberately not required for owner/family login.
    if not configured(
        CLIENT_ID, CLIENT_SECRET, SCREENER_REDIRECT_URI,
        SCREENER_APP_URL, BOT_TOKEN, GUILD_ID, SIGNING_SECRET
    ):
        raise HTTPException(503, "Screener login is not configured")

    try:
        state_data = serializer().loads(state, max_age=600)
        if state_data.get("purpose") != "screener":
            raise ValueError("Invalid login purpose")
    except Exception:
        raise HTTPException(400, "Sign-in expired. Please try again.")

    async with httpx.AsyncClient(timeout=20) as client:
        token_response = await client.post(
            "https://discord.com/api/oauth2/token",
            data={
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": SCREENER_REDIRECT_URI
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"}
        )
        if token_response.status_code != 200:
            logger.error(
                "Screener Discord OAuth failed: HTTP %s",
                token_response.status_code
            )
            raise HTTPException(400, "Discord sign-in failed")

        access_token = token_response.json().get("access_token")
        user_response = await client.get(
            "https://discord.com/api/users/@me",
            headers={"Authorization": f"Bearer {access_token}"}
        )
        if user_response.status_code != 200:
            raise HTTPException(400, "Could not verify Discord account")

        discord_id = str(user_response.json().get("id", ""))
        guild_response = await client.get(
            f"https://discord.com/api/v10/guilds/{GUILD_ID}/members/{discord_id}",
            headers={"Authorization": f"Bot {BOT_TOKEN}"}
        )
        if guild_response.status_code == 404:
            raise HTTPException(
                403,
                "Join the Snowman Shark Discord server before signing in."
            )
        if guild_response.status_code != 200:
            raise HTTPException(502, "Could not verify Discord server membership")

    # Owner access is based only on the explicitly configured owner Discord ID.
    if OWNER_DISCORD_ID and discord_id == OWNER_DISCORD_ID:
        access_plan = "owner"

    # Family access is an exact-ID allowlist, limited to six accounts.
    elif discord_id in FAMILY_DISCORD_IDS:
        access_plan = "family"
        # Role assignment is helpful for Discord organization, but is NOT
        # the authorization check. An assignment failure does not block login.
        if FAMILY_ROLE:
            try:
                await change_role(discord_id, FAMILY_ROLE, True)
            except Exception:
                logger.exception(
                    "Could not assign family role to allowlisted user %s",
                    discord_id
                )

    else:
        try:
            has_access = screener_has_vip_access(discord_id)
        except Exception:
            logger.exception("Stripe VIP entitlement check failed")
            raise HTTPException(
                502,
                "Could not verify VIP subscription. Please try again."
            )

        if not has_access:
            raise HTTPException(
                403,
                "Screener access requires an active or trialing $29.99 VIP subscription."
            )
        access_plan = "vip"

    session_token = screener_serializer().dumps({
        "discord_id": discord_id,
        "plan": access_plan
    })
    return RedirectResponse(
        SCREENER_APP_URL + "?" + urlencode({"vip_token": session_token}),
        status_code=303
    )


@app.post("/screener/verify")
async def screener_verify(request: Request):
    try:
        body = await request.json()
        token = body.get("token", "")
        session_data = screener_serializer().loads(token, max_age=43200)
        discord_id = str(session_data.get("discord_id", ""))
        plan = session_data.get("plan")

        if not discord_id:
            return JSONResponse({"valid": False}, status_code=401)

        # Re-check the authorization source on every app verification.
        if plan == "owner":
            if not OWNER_DISCORD_ID or discord_id != OWNER_DISCORD_ID:
                return JSONResponse({"valid": False}, status_code=403)

        elif plan == "family":
            if discord_id not in FAMILY_DISCORD_IDS:
                return JSONResponse({"valid": False}, status_code=403)

        elif plan == "vip":
            if not screener_has_vip_access(discord_id):
                return JSONResponse({"valid": False}, status_code=403)

        else:
            return JSONResponse({"valid": False}, status_code=401)

        return JSONResponse({"valid": True, "plan": plan})

    except (BadSignature, SignatureExpired):
        return JSONResponse({"valid": False}, status_code=401)
    except Exception:
        logger.exception("Screener session verification failed")
        return JSONResponse(
            {"valid": False, "error": "Verification unavailable"},
            status_code=503
        )
        @app.get("/membership", response_class=HTMLResponse)
async def membership_page():
    return """
<!DOCTYPE html>
<html>
<head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Snowman Trading Community</title>
<style>
body {
    margin: 0;
    padding: 25px 15px;
    background: #101827;
    color: white;
    font-family: Arial, sans-serif;
    text-align: center;
}
h1 { color: #f5c542; }
.subtitle { color: #ccc; margin-bottom: 25px; }
.cards {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 20px;
}
.card {
    background: #202c40;
    border: 2px solid #64748b;
    border-radius: 15px;
    padding: 25px;
    width: 290px;
    max-width: 85%;
}
.vip { border-color: #f5c542; }
.price {
    font-size: 32px;
    color: #f5c542;
    font-weight: bold;
}
ul {
    text-align: left;
    line-height: 2;
    padding-left: 20px;
}
button {
    background: #f5c542;
    color: #101827;
    border: none;
    padding: 14px 25px;
    border-radius: 8px;
    font-size: 16px;
    font-weight: bold;
    width: 100%;
    cursor: pointer;
}
a { text-decoration: none; }
.trial {
    color: #f5c542;
    font-size: 20px;
    font-weight: bold;
    margin: 30px 0;
}
</style>
</head>
<body>

<h1>⛄🦈 Snowman Trading Community</h1>
<p class="subtitle">Choose the membership that's right for you!</p>

<p>
<a href="https://discord.gg/fn5w74huQ" style="color:#f5c542;">
Join Our Discord Server First
</a>
</p>

<div class="cards">

<div class="card">
<h2>Community Membership</h2>
<div class="price">$15.00</div>
<p>Per Month</p>
<ul>
<li>Discord Community Access</li>
<li>Trading Floor</li>
<li>Market News & Discussions</li>
<li>Connect with Other Traders</li>
<li>No Premium Trading Alerts</li>
<li>No Screener Access</li>
</ul>
<a href="/start?plan=discord">
<button>JOIN COMMUNITY</button>
</a>
</div>

<div class="card vip">
<h2>⭐ VIP Membership</h2>
<div class="price">$29.99</div>
<p>Per Month</p>
<ul>
<li>Everything in Community</li>
<li>Full Snowman Shark Finder Screener</li>
<li>Premium Trading Alerts</li>
<li>Breakout & Breakdown Signals</li>
<li>Exclusive VIP Trading Channels</li>
</ul>
<a href="/start?plan=vip">
<button>JOIN VIP</button>
</a>
</div>

</div>

<div class="trial">🎉 7-DAY FREE TRIAL AVAILABLE WITH BOTH PLANS!</div>

<p>Join Discord first, sign in with Discord, and continue to secure checkout.</p>
<p>Monthly subscription begins after your free trial unless canceled.</p>

<hr>
<p>⛄ Snowman Trading Community 🦈</p>

</body>
</html>
"""