"""Every language the ready-made agent speaks is complete, in the right script, and wired to the voice."""

import re
import typing
from types import SimpleNamespace

import pytest

from api.routes import onboarding
from api.schemas.ai_model_configuration import (
    ManagedAIModelConfiguration,
    OrganizationAIModelConfigurationV2,
)
from api.services.configuration.managed import _stt_language
from api.services.configuration.options.sarvam import SARVAM_LANGUAGES
from api.services.workflow_generator.smb_languages import (
    BETA_LANGUAGES,
    LABELS,
    LANGUAGES,
    TEMPLATE_TEXT,
    TEXT,
    VOICE_LANGUAGE,
    WHATSAPP_LANGUAGE,
)
from api.services.workflow_generator.smb_template import (
    Faq,
    OwnerTransfer,
    SmbBusiness,
    WhatsAppConfirmation,
    build_smb_workflow,
    greeting_text,
    suggested_template_text,
)

# The Unicode block each regional language is written in.
SCRIPT = {
    "hi": r"ऀ-ॿ",
    "hinglish": r"ऀ-ॿ",
    "mr": r"ऀ-ॿ",
    "ta": r"஀-௿",
    "te": r"ఀ-౿",
    "bn": r"ঀ-৿",
    "kn": r"ಀ-೿",
}
SPOKEN_KEYS = [
    k for k in TEXT["en"] if k not in ("style", "gender_f", "gender_m", "ack")
]


def test_the_language_list_is_the_same_everywhere():
    api_codes = set(typing.get_args(onboarding.LanguageCode))
    assert api_codes == set(LANGUAGES) == set(VOICE_LANGUAGE) == set(LABELS)
    assert set(WHATSAPP_LANGUAGE) == set(TEMPLATE_TEXT) == set(LANGUAGES)
    assert BETA_LANGUAGES <= set(LANGUAGES) and "hi" not in BETA_LANGUAGES


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_language_has_every_line_the_english_one_has(language):
    assert set(TEXT[language]) == set(TEXT["en"])
    for key, value in TEXT[language].items():
        assert isinstance(value, str)
        if key not in ("gender_f", "gender_m"):
            assert value.strip(), f"{language}.{key} is empty"


@pytest.mark.parametrize("language", LANGUAGES)
def test_greetings_carry_the_name_and_the_business_and_nothing_else_to_fill(language):
    for key in ("greeting_f", "greeting_m"):
        line = TEXT[language][key]
        assert "{name}" in line and "{business}" in line
        line.format(name="Riya", business="Glow")  # no stray braces
    business = SmbBusiness("Glow Salon", "salon", language, agent_name="Riya")
    assert "Riya" in greeting_text(business) and "Glow Salon" in greeting_text(business)


@pytest.mark.parametrize("language", [code for code in LANGUAGES if code in SCRIPT])
def test_spoken_lines_are_written_in_the_languages_own_script(language):
    letters = re.compile(f"[{SCRIPT[language]}]")
    for key in SPOKEN_KEYS:
        text = TEXT[language][key]
        native = len(letters.findall(text))
        latin = len(
            re.findall(
                r"[A-Za-z]", text.replace("{name}", "").replace("{business}", "")
            )
        )
        if language != "hinglish":
            assert native > latin, f"{language}.{key} is mostly Latin: {text}"
    if language == "hinglish":
        # English words are the point; the sentences stay Hindi
        in_hindi = [k for k in SPOKEN_KEYS if letters.search(TEXT[language][k])]
        assert len(in_hindi) >= len(SPOKEN_KEYS) * 0.8


@pytest.mark.parametrize(
    "language", [c for c in LANGUAGES if c not in ("hi", "hinglish")]
)
def test_languages_without_gendered_verbs_do_not_ask_for_them(language):
    if language == "en" or language in BETA_LANGUAGES:
        assert TEXT[language]["gender_f"] == "" and TEXT[language]["gender_m"] == ""
        assert (
            TEXT[language]["greeting_f"] == TEXT[language]["greeting_m"]
            or language == "en"
        )


def test_hindi_and_hinglish_keep_their_verb_forms():
    for language in ("hi", "hinglish"):
        assert "रही" in TEXT[language]["greeting_f"]
        assert "रहा" in TEXT[language]["greeting_m"]
        assert "feminine" in TEXT[language]["gender_f"]
        assert "masculine" in TEXT[language]["gender_m"]


def test_hinglish_tells_the_model_to_follow_the_caller():
    style = TEXT["hinglish"]["style"]
    assert (
        "English" in style and "Roman" in style
    )  # no Roman Hindi; English when the caller uses it


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_voice_language_exists_and_the_transcriber_knows_it(language):
    code = VOICE_LANGUAGE[language]
    assert code in SARVAM_LANGUAGES
    # not the auto-detect fallback, which mishears short replies
    assert _stt_language(code) != "multi"


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_whatsapp_text_has_its_three_variables(language):
    text = TEMPLATE_TEXT[language]
    assert all(f"{{{{{n}}}}}" in text for n in (1, 2, 3)) and "{business}" in text
    suggested = suggested_template_text(SmbBusiness("Glow Salon", "salon", language))
    assert "Glow Salon" in suggested and "{business}" not in suggested


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_language_builds_the_whole_agent_with_every_option(language):
    business = SmbBusiness(
        "Glow Salon",
        "clinic",
        language,
        faqs=(Faq("Q?", "A."),),
    )
    built = build_smb_workflow(
        business,
        whatsapp=WhatsAppConfirmation("pn", "tok", "booking"),
        owner_email="o@example.com",
        transfer=OwnerTransfer("t-1"),
    )
    nodes = built["workflow_definition"]["nodes"]
    whatsapp = next(n for n in nodes if n["type"] == "whatsapp_followup")
    assert whatsapp["data"]["whatsapp_language"] == WHATSAPP_LANGUAGE[language]
    start = next(n for n in nodes if n["type"] == "startCall")
    assert start["data"]["greeting"] == greeting_text(business)
    # the confirmation and goodbye are said in the language, word for word
    edges = built["workflow_definition"]["edges"]
    confirmed = next(e for e in edges if e["data"]["label"] == "Booking confirmed")
    # No calendar is connected, so the caller hears that the request is noted.
    assert TEXT[language]["requested"] in confirmed["data"]["transition_speech"]
    assert TEXT[language]["confirmed"] not in confirmed["data"]["transition_speech"]


# --- the voice follows the language ---------------------------------------------


def _resolved(monkeypatch, *, organization=None, source="organization_v2"):
    async def fake(organization_id):
        return SimpleNamespace(organization_configuration=organization, source=source)

    monkeypatch.setattr(onboarding, "get_resolved_ai_model_configuration", fake)


def _managed_org(**kw):
    return OrganizationAIModelConfigurationV2(
        mode="managed", managed=ManagedAIModelConfiguration(**kw)
    )


async def test_a_tamil_agent_on_a_hindi_organization_gets_a_tamil_voice(monkeypatch):
    _resolved(monkeypatch, organization=_managed_org(voice="ritu", speed=1.2))

    managed, override = await onboarding._voice_language_override(1, "ta", None)

    assert managed and override["managed"]["language"] == "ta-IN"
    assert (
        override["managed"]["voice"] == "ritu" and override["managed"]["speed"] == 1.2
    )


async def test_no_override_when_the_organization_already_speaks_the_language(
    monkeypatch,
):
    _resolved(monkeypatch, organization=_managed_org(language="en-IN"))
    assert await onboarding._voice_language_override(1, "en", None) == (True, None)


async def test_hinglish_uses_the_hindi_voice(monkeypatch):
    _resolved(monkeypatch, organization=_managed_org(language="hi-IN"))
    assert await onboarding._voice_language_override(1, "hinglish", None) == (
        True,
        None,
    )
    _resolved(monkeypatch, organization=_managed_org(language="en-IN"))
    _, override = await onboarding._voice_language_override(1, "hinglish", None)
    assert override["managed"]["language"] == "hi-IN"


async def test_organizations_on_their_own_keys_are_left_alone(monkeypatch):
    _resolved(monkeypatch, organization=SimpleNamespace(mode="byok", managed=None))
    assert await onboarding._voice_language_override(1, "ta", None) == (False, None)
    # even a leftover managed block does not make a BYOK organization managed
    _resolved(
        monkeypatch,
        organization=SimpleNamespace(
            mode="byok", managed=ManagedAIModelConfiguration()
        ),
    )
    assert await onboarding._voice_language_override(1, "ta", None) == (False, None)
    _resolved(monkeypatch, organization=None, source="empty")
    assert await onboarding._voice_language_override(1, "ta", None) == (False, None)


async def test_a_new_organization_on_the_managed_default_is_covered_too(monkeypatch):
    _resolved(monkeypatch, organization=None, source="managed_default")
    _, override = await onboarding._voice_language_override(1, "bn", None)
    assert override["managed"]["language"] == "bn-IN"


async def test_the_voice_an_owner_picked_for_this_agent_survives_a_language_change(
    monkeypatch,
):
    _resolved(monkeypatch, organization=_managed_org())
    existing = _managed_org(voice="kavya", language="ta-IN").model_dump(
        mode="json", exclude_none=True
    )

    _, override = await onboarding._voice_language_override(1, "te", existing)
    assert (override["managed"]["voice"], override["managed"]["language"]) == (
        "kavya",
        "te-IN",
    )
    # and the same language again keeps the override instead of dropping the voice choice
    _, same = await onboarding._voice_language_override(1, "hi", existing)
    assert (
        same["managed"]["voice"] == "kavya" and same["managed"]["language"] == "hi-IN"
    )


async def test_a_male_agent_gets_the_male_default_voice_even_when_the_language_matches(
    monkeypatch,
):
    _resolved(monkeypatch, organization=_managed_org(language="hi-IN", voice="priya"))
    managed, override = await onboarding._voice_language_override(1, "hi", None, "male")
    assert managed and override["managed"]["voice"] == "amit"


async def test_a_female_agent_on_the_default_voice_needs_no_override(monkeypatch):
    _resolved(monkeypatch, organization=_managed_org(language="hi-IN", voice="priya"))
    assert await onboarding._voice_language_override(1, "hi", None, "female") == (
        True,
        None,
    )


async def test_a_voice_the_owner_picked_is_never_swapped(monkeypatch):
    _resolved(monkeypatch, organization=_managed_org(language="hi-IN", voice="ritu"))
    assert await onboarding._voice_language_override(1, "hi", None, "male") == (
        True,
        None,
    )


async def test_switching_an_agent_back_to_female_restores_the_default_female_voice(
    monkeypatch,
):
    _resolved(monkeypatch, organization=_managed_org(language="hi-IN"))
    existing = {
        "mode": "managed",
        "managed": _managed_org(language="hi-IN", voice="amit").managed.model_dump(
            mode="json"
        ),
    }
    _, override = await onboarding._voice_language_override(1, "hi", existing, "female")
    assert override["managed"]["voice"] == "priya"


async def test_a_voice_the_owner_picks_in_setup_wins_over_the_gender_default(
    monkeypatch,
):
    _resolved(monkeypatch, organization=_managed_org(language="hi-IN", voice="priya"))
    _, override = await onboarding._voice_language_override(
        1, "hi", None, "male", "rahul"
    )
    assert override["managed"]["voice"] == "rahul"
    # Picking the voice the organization already has needs no override of its own.
    assert await onboarding._voice_language_override(
        1, "hi", None, "female", "priya"
    ) == (
        True,
        None,
    )


def test_setup_only_accepts_a_voice_ringent_offers():
    from api.routes.onboarding import AgentSettings

    assert AgentSettings(business_name="Gym", voice="rahul").voice == "rahul"
    assert AgentSettings(business_name="Gym", voice="").voice is None
    with pytest.raises(ValueError):
        AgentSettings(business_name="Gym", voice="not-a-voice")
