"""Email and password sign-in for the portal's own pages.

The pages post JSON here and WorkOS does the rest: it stores and checks the password and
sends the emails. Passwords and codes only pass through; they are never stored or logged.

Every answer is one of
  {"redirect": "/app/"}       done, or a step only WorkOS's own page has
  {"verify": true}            enter the code from the email (/verify-email/)
  {"detail": "...", "code"}   what went wrong, in words for the person
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, SecretStr

from getmatics.auth import tokens
from getmatics.auth.routes import (
    complete,
    get_identity_provider,
    page,
    safe_next,
    wait_for_code,
)
from getmatics.auth.workos import AuthError, AuthRefused, AuthResult, Client, IdentityProvider
from getmatics.config import get_settings
from getmatics.ratelimit import Attempts

log = logging.getLogger(__name__)

NEXT_COOKIE = "gm_reset_next"  # where a password reset should end up
NEXT_MAX_AGE = 1800
WINDOW = 15 * 60

# Steps our pages do not have. WorkOS's own page does, so continue there.
HOSTED_STEPS = {
    "mfa_challenge",
    "mfa_enrollment",
    "organization_authentication_methods_required",
    "organization_selection_required",
    "radar_email_challenge",
    "radar_sms_challenge",
    "sso_required",
}
UNAVAILABLE = "Sign-in is not available right now. Please try again in a minute."


class SignInLimits:
    """Wrong passwords per email (from one address, and from anywhere) and emails sent."""

    def __init__(self) -> None:
        self.wrong = Attempts(WINDOW)
        self.mails = Attempts(WINDOW)

    def check(self, email: str, ip: str) -> None:
        if self.wrong.count(f"{email}|{ip}") >= 10 or self.wrong.count(email) >= 50:
            raise HTTPException(
                429, "Too many attempts. Wait 15 minutes, or reset your password to get back in."
            )

    def failed(self, email: str, ip: str) -> None:
        self.wrong.add(f"{email}|{ip}")
        self.wrong.add(email)

    def may_mail(self, key: str) -> bool:
        if self.mails.count(key) >= 4:
            return False
        self.mails.add(key)
        return True


def same_origin(request: Request) -> None:
    """These calls set the session cookie, so another website must not be able to make
    them in someone's browser (signing them in to an account that is not theirs)."""
    site = request.headers.get("sec-fetch-site", "same-origin")
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if site != "same-origin" or kind != "application/json":
        raise HTTPException(403, "Open getmatics to sign in.")


router = APIRouter(prefix="/auth/password", tags=["auth"])
Idp = Annotated[IdentityProvider, Depends(get_identity_provider)]
Post = Depends(same_origin)


def _limits(request: Request) -> SignInLimits:
    return request.app.state.sign_in_limits


Limits = Annotated[SignInLimits, Depends(_limits)]


class SignInIn(BaseModel):
    email: str
    password: SecretStr
    next: str | None = None


class SignUpIn(SignInIn):
    name: str = ""


class VerifyIn(BaseModel):
    code: str
    next: str | None = None


class ForgotIn(BaseModel):
    email: str
    next: str | None = None


class ResetIn(BaseModel):
    token: str
    password: SecretStr


def _email(value: str) -> str:
    email = value.strip().lower()
    local, _, domain = email.rpartition("@")
    if not local or "." not in domain or " " in email or len(email) > 254:
        raise HTTPException(400, "Enter a valid email address.")
    return email


def _password(value: SecretStr) -> str:
    if not value.get_secret_value():
        raise HTTPException(400, "Enter your password.")
    return value.get_secret_value()


def _client(request: Request) -> Client:
    return Client(
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _password_problem(refused: AuthRefused) -> str | None:
    """What is wrong with a new password, from WorkOS's list of reasons."""
    messages = {
        "password_too_long": "Use a shorter password (72 characters at most).",
        "password_contains_email": "Your password must not contain your email address.",
        "password_pwned": "This password appeared in a data leak elsewhere. Choose another one.",
    }
    for reason in refused.reasons:
        code = str(reason.get("code") or "")
        if code == "password_too_short":
            return f"Use at least {reason.get('minimum_length') or 10} characters."
        if code == "password_too_weak":
            return "This password is too easy to guess. Add a few more words or characters."
        if code in messages:
            return messages[code]
        if code.startswith("password_") and "token" not in code:
            return str(reason.get("message") or "Choose a different password.")
    if refused.code == "password_strength_error":
        return "This password is too easy to guess. Add a few more words or characters."
    return None


def _problem(status: int, detail: str, code: str) -> JSONResponse:
    return JSONResponse({"detail": detail, "code": code}, status_code=status)


def _other(refused: AuthError, next: str | None) -> JSONResponse:
    """Answers any sign-in step or failure the caller did not handle itself."""
    if isinstance(refused, AuthRefused):
        if refused.code == "email_verification_required":
            response = JSONResponse({"verify": True})
            wait_for_code(response, refused)
            return response
        if refused.code in HOSTED_STEPS:
            return JSONResponse({"redirect": page("/auth/hosted", next=safe_next(next))})
        if refused.code == "compromised_password_remediation_required":
            return _problem(
                400,
                "This password appeared in a data leak elsewhere. Reset it to sign in.",
                "reset",
            )
        if refused.status == 429:
            return _problem(429, "Too many attempts. Wait a few minutes, then try again.", "wait")
    log.warning("sign-in failed: %s", refused)
    return _problem(502, UNAVAILABLE, "unavailable")


async def _signed_in(result: AuthResult, next: str | None, referral: str | None) -> JSONResponse:
    response = JSONResponse({"redirect": safe_next(next) or "/app/"})
    await complete(response, result, referral)
    return response


@router.post("/login", dependencies=[Post])
async def login(
    body: SignInIn,
    request: Request,
    idp: Idp,
    limits: Limits,
    gm_ref: Annotated[str | None, Cookie()] = None,
):
    email, password, ip = _email(body.email), _password(body.password), _ip(request)
    limits.check(email, ip)
    try:
        result = await idp.sign_in(email, password, _client(request))
    except AuthRefused as exc:
        if exc.code == "invalid_credentials":
            limits.failed(email, ip)
            return _problem(400, "Wrong email or password.", "wrong")
        return _other(exc, body.next)
    except AuthError as exc:
        return _other(exc, body.next)
    limits.wrong.clear(f"{email}|{ip}")
    return await _signed_in(result, body.next, gm_ref)


@router.post("/signup", dependencies=[Post])
async def signup(
    body: SignUpIn,
    request: Request,
    idp: Idp,
    limits: Limits,
    gm_ref: Annotated[str | None, Cookie()] = None,
):
    email, password, ip = _email(body.email), _password(body.password), _ip(request)
    first, _, last = " ".join(body.name.split())[:120].partition(" ")
    limits.check(email, ip)
    client = _client(request)
    exists = False
    try:
        try:
            await idp.sign_up(email, password, first, last, client)
        except AuthRefused as exc:
            exists = exc.has("email_not_available")
            if not exists:
                raise
        # Also when the account exists: someone who left before entering the code signs up
        # again with the same password, and simply gets a new code.
        result = await idp.sign_in(email, password, client)
    except AuthRefused as exc:
        if exists and exc.code == "invalid_credentials":
            limits.failed(email, ip)
            return _problem(400, "There is already an account with this email.", "exists")
        if problem := _password_problem(exc):
            return _problem(400, problem, "password")
        if exc.has("email_required") or exc.has("invalid_email"):
            return _problem(400, "Enter a valid email address.", "email")
        return _other(exc, body.next)
    except AuthError as exc:
        return _other(exc, body.next)
    return await _signed_in(result, body.next, gm_ref)


@router.get("/verify")
async def waiting(gm_verify: Annotated[str | None, Cookie()] = None):
    """The address the code went to, for the page that asks for it."""
    pending = tokens.verify(gm_verify, "verify")
    return {"email": pending.get("em") if pending else None}


def _pending(cookie: str | None) -> dict:
    pending = tokens.verify(cookie, "verify")
    if not pending or not pending.get("pt"):
        raise HTTPException(410, "This took too long. Sign in again to get a new code.")
    return pending


@router.post("/verify", dependencies=[Post])
async def verify(
    body: VerifyIn,
    request: Request,
    idp: Idp,
    gm_verify: Annotated[str | None, Cookie()] = None,
    gm_ref: Annotated[str | None, Cookie()] = None,
):
    pending = _pending(gm_verify)
    code = "".join(c for c in body.code if c.isalnum())
    if not code:
        raise HTTPException(400, "Enter the code from the email.")
    try:
        result = await idp.verify_email(code, pending["pt"], _client(request))
    except AuthRefused as exc:
        if exc.has("invalid_pending_authentication_token"):
            return _problem(410, "This took too long. Sign in again to get a new code.", "expired")
        if "expired" in exc.code or "previously_used" in exc.code or "too_many" in exc.code:
            return _problem(400, "This code no longer works. Send a new one.", "code")
        if "one_time_code" in exc.code:  # invalid_one_time_code
            return _problem(400, "That code is not right. Check the newest email.", "code")
        return _other(exc, body.next)
    except AuthError as exc:
        return _other(exc, body.next)
    return await _signed_in(result, body.next, gm_ref)


@router.post("/resend", dependencies=[Post])
async def resend(idp: Idp, limits: Limits, gm_verify: Annotated[str | None, Cookie()] = None):
    pending = _pending(gm_verify)
    if not pending.get("ev"):
        raise HTTPException(410, "Sign in again to get a new code.")
    if not limits.may_mail(f"code|{pending.get('em')}"):
        raise HTTPException(429, "We have sent several codes already. Try again in 15 minutes.")
    try:
        await idp.resend_verification(pending["ev"])
    except AuthError as exc:
        return _other(exc, None)
    return {"sent": True}


@router.post("/forgot", dependencies=[Post])
async def forgot(body: ForgotIn, idp: Idp, limits: Limits):
    """Always the same answer, so nobody can find out which emails have an account."""
    email = _email(body.email)
    if limits.may_mail(f"reset|{email}"):
        try:
            await idp.send_password_reset(email)
        except AuthRefused as exc:
            if exc.status != 404:
                return _other(exc, None)
        except AuthError as exc:
            return _other(exc, None)
    response = JSONResponse({"sent": True})
    # The emailed link cannot carry it: remember here what they were on their way to,
    # such as connecting ChatGPT. Browsers drop cookies over 4 KB.
    target = safe_next(body.next)
    if target and len(target) < 2500:
        response.set_cookie(
            NEXT_COOKIE,
            tokens.sign({"next": target}, NEXT_MAX_AGE, "reset_next"),
            max_age=NEXT_MAX_AGE,
            httponly=True,
            secure=get_settings().secure_cookies,
            samesite="lax",
            path="/auth",
        )
    return response


@router.post("/reset", dependencies=[Post])
async def reset(
    body: ResetIn,
    request: Request,
    idp: Idp,
    limits: Limits,
    gm_reset_next: Annotated[str | None, Cookie()] = None,
    gm_ref: Annotated[str | None, Cookie()] = None,
):
    password = _password(body.password)
    try:
        email = await idp.reset_password(body.token, password)
    except AuthRefused as exc:
        if exc.status == 404 or exc.has("password_reset_token_expired") or not body.token:
            return _problem(
                410, "This link has expired or was already used. Request a new one.", "expired"
            )
        if problem := _password_problem(exc):
            return _problem(400, problem, "password")
        return _other(exc, None)
    except AuthError as exc:
        return _other(exc, None)

    stored = tokens.verify(gm_reset_next, "reset_next") or {}
    target = safe_next(stored.get("next"))
    limits.wrong.clear(email.lower())
    limits.wrong.clear(f"{email.lower()}|{_ip(request)}")
    # The new password works now; sign in with it rather than asking for it again.
    try:
        result = await idp.sign_in(email, password, _client(request))
    except AuthError:
        response = JSONResponse({"redirect": page("/login/", notice="reset", next=target)})
    else:
        response = await _signed_in(result, target, gm_ref)
    response.delete_cookie(NEXT_COOKIE, path="/auth")
    return response
