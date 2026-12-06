import os
import secrets
import logging
from urllib.parse import urlencode

import httpx
import stripe
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, JSONResponse
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

# Logging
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
SIGNING_SECRET = os.getenv("APP_SIGNING_SECRET", "")

if STRIPE_SECRET_KEY:
    stripe.api_key = STRIPE_SECRET_KEY


def serializer():
    if not SIGNING_SECRET:
        raise RuntimeError("Missing APP_SIGNING_SECRET")

    return URLSafeTimedSerializer(
        SIGNING_SECRET,
        salt="discord-oauth"
    )


def configured(*values):
    return all(values)


def stripe_object_to_dict(obj):
    """Convert Stripe API objects into ordinary Python dictionaries."""
    if isinstance(obj, dict):
        return obj

    if hasattr(obj, "to_dict"):
        return obj.to_dict()

    raise TypeError(
        f"Unexpected Stripe object type: {type(obj).__name__}"
    )


@app.get("/")
def health():
    return {
        "service": "Snowman Shark Membership",
        "status": "running"
    }


@app.get("/start")
def start(plan: str):

    if plan not in ("discord", "vip"):
        raise HTTPException(400, "Invalid membership plan")

    price = DISCORD_PRICE if plan == "discord" else VIP_PRICE

    if not configured(
        STRIPE_SECRET_KEY,
        price,
        CLIENT_ID,
        REDIRECT_URI,
        SIGNING_SECRET
    ):
        raise HTTPException(
            503,
            "Membership service is not configured"
        )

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
        raise HTTPException(
            400,
            "Sign-in expired. Please try again."
        )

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
            headers={
                "Content-Type": "application/x-www-form-urlencoded"
            }
        )

        if token.status_code != 200:
            logger.error(
                "Discord OAuth token failed: HTTP %s",
                token.status_code
            )
            raise HTTPException(400, "Discord sign-in failed")

        access_token = token.json()["access_token"]

        user = await client.get(
            "https://discord.com/api/users/@me",
            headers={
                "Authorization": f"Bearer {access_token}"
            }
        )

        if user.status_code != 200:
            raise HTTPException(
                400,
                "Could not verify Discord account"
            )

        discord_id = str(user.json()["id"])

        member = await client.get(
            f"https://discord.com/api/v10/guilds/{GUILD_ID}/members/{discord_id}",
            headers={
                "Authorization": f"Bot {BOT_TOKEN}"
            }
        )

        if member.status_code == 404:
            raise HTTPException(
                400,
                "Join the Snowman Shark Discord server before subscribing."
            )

        if member.status_code != 200:
            raise HTTPException(
                502,
                "Could not verify server membership"
            )

    try:

        checkout = stripe.checkout.Session.create(
            mode="subscription",
            line_items=[
                {
                    "price": price,
                    "quantity": 1
                }
            ],
            success_url=os.getenv("CHECKOUT_SUCCESS_URL"),
            cancel_url=os.getenv("CHECKOUT_CANCEL_URL"),
            client_reference_id=discord_id,
            metadata={
                "discord_user_id": discord_id,
                "plan": plan
            },
            subscription_data={
                "trial_period_days": 7,
                "metadata": {
                    "discord_user_id": discord_id,
                    "plan": plan
                }
            },
            allow_promotion_codes=True
        )

    except Exception:
        logger.exception("Stripe checkout creation failed")
        raise HTTPException(
            502,
            "Could not create checkout session"
        )

    return RedirectResponse(
        checkout.url,
        status_code=303
    )


async def change_role(user_id, role_id, add):

    if not configured(BOT_TOKEN, GUILD_ID, role_id):
        raise RuntimeError(
            "Discord role settings are incomplete"
        )

    url = (
        f"https://discord.com/api/v10/guilds/{GUILD_ID}"
        f"/members/{user_id}/roles/{role_id}"
    )

    headers = {
        "Authorization": f"Bot {BOT_TOKEN}"
    }

    async with httpx.AsyncClient(timeout=20) as client:

        if add:
            response = await client.put(
                url,
                headers=headers
            )
        else:
            response = await client.delete(
                url,
                headers=headers
            )

    if response.status_code != 204:
        logger.error(
            "Discord role update failed. "
            "User=%s Role=%s Add=%s HTTP=%s Response=%s",
            user_id,
            role_id,
            add,
            response.status_code,
            response.text[:1000]
        )

        raise RuntimeError(
            f"Discord role update failed: HTTP {response.status_code}"
        )

    logger.info(
        "Discord role updated successfully. User=%s Role=%s Add=%s",
        user_id,
        role_id,
        add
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


@app.post("/stripe/webhook")
async def stripe_webhook(request: Request):

    if not configured(
        STRIPE_SECRET_KEY,
        STRIPE_WEBHOOK_SECRET
    ):
        raise HTTPException(
            503,
            "Stripe webhook is not configured"
        )

    payload = await request.body()
    signature = request.headers.get("stripe-signature")

    try:

        event = stripe.Webhook.construct_event(
            payload,
            signature,
            STRIPE_WEBHOOK_SECRET
        )

    except Exception:
        logger.exception(
            "Stripe webhook signature verification failed"
        )
        raise HTTPException(
            400,
            "Invalid Stripe signature"
        )

    event_type = event["type"]

    # IMPORTANT FIX:
    # Stripe returns a Subscription object here.
    # Convert it before using dictionary methods.
    obj = stripe_object_to_dict(
        event["data"]["object"]
    )

    logger.info(
        "Stripe webhook received: %s",
        event_type
    )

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
                user_id,
                plan,
                status
            )

            if not user_id or plan not in ("discord", "vip"):

                logger.error(
                    "Subscription metadata missing or invalid. "
                    "Subscription=%s Metadata=%s",
                    obj.get("id"),
                    metadata
                )

                return JSONResponse({
                    "received": True,
                    "warning": "Missing or invalid subscription metadata"
                })

            if status in ("active", "trialing"):

                await sync_roles(
                    str(user_id),
                    plan
                )

            elif status in (
                "canceled",
                "unpaid",
                "incomplete_expired"
            ):

                await sync_roles(
                    str(user_id),
                    None
                )

        elif event_type == "customer.subscription.deleted":

            metadata = obj.get("metadata") or {}
            user_id = metadata.get("discord_user_id")

            if user_id:

                logger.info(
                    "Removing paid roles for user %s",
                    user_id
                )

                await sync_roles(
                    str(user_id),
                    None
                )

            else:

                logger.error(
                    "Deleted subscription missing Discord user ID. "
                    "Subscription=%s",
                    obj.get("id")
                )

        # Failed invoices do not immediately remove access.
        # Stripe may retry the payment.

    except Exception:

        logger.exception(
            "Membership webhook processing failed. Event=%s",
            event_type
        )

        raise HTTPException(
            500,
            "Membership update failed; Stripe can retry"
        )

    return JSONResponse({
        "received": True
    })