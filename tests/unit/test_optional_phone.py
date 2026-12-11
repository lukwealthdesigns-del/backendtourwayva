"""Two-step sign-up: the phone number is optional at sign-up and can be added once, without an emailed code."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.exceptions import ConflictError
from app.modules.auth.schemas import GoogleCompleteRequest, SignupRequest
from app.modules.users.schemas import MePublic, PhoneSetRequest
from app.modules.users.service import UserService

_BASE = dict(first_name="Ada", last_name="Obi", username="ada_obi", email="ada@example.com",
             password="Passw0rdX", confirm_password="Passw0rdX")


def test_signup_without_a_phone_is_valid():
    assert SignupRequest(**_BASE).phone_number is None


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_phone_counts_as_not_provided(blank):
    assert SignupRequest(**_BASE, phone_number=blank).phone_number is None


def test_a_provided_phone_is_still_validated_and_normalised():
    assert SignupRequest(**_BASE, phone_number="+234 801 234 5678").phone_number == "+2348012345678"
    with pytest.raises(ValidationError):
        SignupRequest(**_BASE, phone_number="not-a-number")


def test_google_complete_phone_is_optional():
    base = dict(signup_token="x" * 30, username="ada_obi")
    assert GoogleCompleteRequest(**base).phone_number is None
    assert GoogleCompleteRequest(**base, phone_number=" ").phone_number is None
    assert GoogleCompleteRequest(**base, phone_number="+234 801 234 5678").phone_number == "+2348012345678"
    with pytest.raises(ValidationError):
        GoogleCompleteRequest(**base, phone_number="nope")


def test_phone_set_request_normalises_and_rejects_extras():
    assert PhoneSetRequest(phone_number="+1 (415) 555-2671").phone_number == "+14155552671"
    with pytest.raises(ValidationError):
        PhoneSetRequest(phone_number="+14155552671", is_admin=True)


def test_me_profile_allows_no_phone():
    assert "phone_number_e164" in MePublic.model_fields
    assert MePublic.model_fields["phone_number_e164"].default is None


class _Repo:
    taken = {"+14155552671"}

    async def phone_exists(self, e164):
        return e164 in self.taken

    async def save(self, user):
        return user


class _Db:
    def __init__(self):
        self.committed = False

    async def commit(self):
        self.committed = True

    async def rollback(self):
        pass


def _service():
    svc = UserService.__new__(UserService)
    svc.db, svc.user_repo = _Db(), _Repo()
    return svc


def _user(phone=None):
    return SimpleNamespace(phone_number_e164=phone, phone_country_code=None, phone_region_code=None)


def test_set_phone_fills_all_three_columns():
    svc, user = _service(), _user()
    asyncio.run(svc.set_phone(user, "+2348012345678"))
    assert (user.phone_number_e164, user.phone_country_code, user.phone_region_code) == ("+2348012345678", "234", "NG")
    assert svc.db.committed


def test_set_phone_refuses_when_one_is_already_on_file():
    with pytest.raises(ConflictError):
        asyncio.run(_service().set_phone(_user("+2348012345678"), "+2348098765432"))


def test_set_phone_refuses_a_number_that_belongs_to_someone_else():
    with pytest.raises(ConflictError):
        asyncio.run(_service().set_phone(_user(), "+14155552671"))
