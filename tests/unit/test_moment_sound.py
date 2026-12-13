"""A moment's sound: an uploaded file or a track from the sound library, nothing else."""
import pytest
from pydantic import ValidationError

from app.modules.moments.schemas import CreateMomentRequest, SoundRef
from app.providers.sound.jamendo_provider import is_jamendo_audio_url


def test_upload_sound_needs_its_upload_and_online_sound_needs_a_link():
    with pytest.raises(ValidationError):
        SoundRef(source="upload")
    with pytest.raises(ValidationError):
        SoundRef(source="online")
    assert SoundRef(source="upload", public_id="moments/u/abc").volume == 100
    assert SoundRef(source="online", url="https://prod-1.storage.jamendo.com/?trackid=1&format=mp31", volume=40).volume == 40


def test_volume_is_a_percentage():
    with pytest.raises(ValidationError):
        SoundRef(source="upload", public_id="x", volume=150)


def test_only_jamendo_hosts_are_accepted_as_online_sounds():
    assert is_jamendo_audio_url("https://prod-1.storage.jamendo.com/?trackid=1")
    assert not is_jamendo_audio_url("https://evil.example.com/jamendo.com/a.mp3")
    assert not is_jamendo_audio_url("http://prod-1.storage.jamendo.com/a.mp3")
    assert not is_jamendo_audio_url("https://jamendo.com.evil.io/a.mp3")


def test_a_sound_alone_is_not_a_post_but_words_plus_a_sound_is():
    with pytest.raises(ValidationError):
        CreateMomentRequest(sound=SoundRef(source="upload", public_id="x"))
    assert CreateMomentRequest(caption="hello", sound=SoundRef(source="upload", public_id="x")).sound is not None
