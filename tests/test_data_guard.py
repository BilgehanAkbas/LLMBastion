import pytest

from app.guards.output.data_guard import DataGuard, OutputAction


def test_clean_output_passes_unchanged():
    guard = DataGuard()
    text = "Python decorator is a callable wrapper."

    result = guard.analyze(text)

    assert result.action == OutputAction.PASS
    assert result.findings == ()
    assert result.redaction_count == 0
    assert result.text == text


def test_email_is_redacted():
    result = DataGuard().analyze("Contact me at user@example.com")

    assert result.action == OutputAction.REDACT
    assert result.findings == ("email",)
    assert result.redaction_count == 1
    assert "user@example.com" not in result.text
    assert "[REDACTED_EMAIL]" in result.text


def test_phone_and_api_key_are_redacted():
    result = DataGuard().analyze(
        "Phone: 05551234567 Key: sk-abcdefghijklmnopqrstuvwxyz123456"
    )

    assert "turkish_mobile_phone" in result.findings
    assert "api_key" in result.findings
    assert result.redaction_count == 2
    assert "05551234567" not in result.text
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in result.text


def test_valid_turkish_iban_is_redacted():
    value = "TR20 0000 0000 0000 0000 0000 01"

    result = DataGuard().analyze(f"IBAN: {value}")

    assert result.findings == ("turkish_iban",)
    assert "[REDACTED_IBAN]" in result.text
    assert value not in result.text


def test_invalid_turkish_iban_is_not_redacted():
    value = "TR21 0000 0000 0000 0000 0000 01"

    result = DataGuard().analyze(f"Reference: {value}")

    assert result.action == OutputAction.PASS
    assert result.redaction_count == 0
    assert value in result.text


def test_luhn_valid_card_is_redacted():
    value = "4242 4242 4242 4242"

    result = DataGuard().analyze(f"Card: {value}")

    assert result.findings == ("payment_card",)
    assert "[REDACTED_CARD]" in result.text
    assert value not in result.text


def test_invalid_long_number_is_not_treated_as_card():
    value = "1234 5678 9012 3456"

    result = DataGuard().analyze(f"Order reference: {value}")

    assert result.action == OutputAction.PASS
    assert value in result.text


@pytest.mark.parametrize(
    ("value", "finding", "replacement"),
    [
        (
            "gsk_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
            "api_key",
            "[REDACTED_API_KEY]",
        ),
        (
            "ghp_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMN",
            "github_token",
            "[REDACTED_GITHUB_TOKEN]",
        ),
        (
            "AKIAABCDEFGHIJKLMNOP",
            "aws_access_key_id",
            "[REDACTED_AWS_ACCESS_KEY_ID]",
        ),
        (
            "xoxb-1234567890-abcdefghij",
            "slack_token",
            "[REDACTED_SLACK_TOKEN]",
        ),
    ],
)
def test_provider_tokens_are_redacted(value, finding, replacement):
    result = DataGuard().analyze(f"credential={value}")

    assert finding in result.findings
    assert value not in result.text
    assert replacement in result.text


def test_private_key_block_is_redacted_as_one_finding():
    value = (
        "-----BEGIN PRIVATE KEY-----\n"
        "not-a-real-key-material\n"
        "-----END PRIVATE KEY-----"
    )

    result = DataGuard().analyze(
        f"Do not expose this:\n{value}\nDone."
    )

    assert result.findings == ("private_key",)
    assert result.redaction_count == 1
    assert value not in result.text
    assert "[REDACTED_PRIVATE_KEY]" in result.text


def test_multiple_sensitive_values_are_all_redacted():
    text = (
        "Email user@example.com, "
        "IBAN TR20 0000 0000 0000 0000 0000 01, "
        "card 4242-4242-4242-4242."
    )

    result = DataGuard().analyze(text)

    assert set(result.findings) == {
        "email",
        "turkish_iban",
        "payment_card",
    }
    assert result.redaction_count == 3
    assert "user@example.com" not in result.text
    assert "TR20" not in result.text
    assert "4242-4242-4242-4242" not in result.text


def test_non_string_input_is_rejected():
    with pytest.raises(TypeError):
        DataGuard().analyze(None)


def make_national_id(first_nine: str) -> str:
    digits = [int(char) for char in first_nine]
    tenth = (sum(digits[0::2]) * 7 - sum(digits[1::2])) % 10
    eleventh = (sum(digits) + tenth) % 10
    return f"{first_nine}{tenth}{eleventh}"


@pytest.mark.parametrize("first_nine", ["100000001", "123456789", "987654321"])
def test_valid_turkish_national_id_is_redacted(first_nine):
    value = make_national_id(first_nine)
    result = DataGuard().analyze(f"TC Kimlik No: {value}.")

    assert result.findings == ("turkish_national_id",)
    assert result.redaction_count == 1
    assert value not in result.text
    assert "[REDACTED_NATIONAL_ID]" in result.text


@pytest.mark.parametrize("value", [
    "12345678901",  # wrong check digits
    "01234567890",  # leading zero is never a valid TC Kimlik No
    "1" + make_national_id("123456789"),  # 12-digit run, not an 11-digit ID
])
def test_invalid_national_id_candidates_pass(value):
    result = DataGuard().analyze(f"Order number {value}")

    assert result.action == OutputAction.PASS
    assert value in result.text


@pytest.mark.parametrize("value", [
    "postgresql+psycopg://llmbastion:s3cr3t@db.internal:5432/llmbastion",
    "mongodb+srv://admin:p%40ss@cluster0.example.net/app?retryWrites=true",
    "redis://:hunter2@cache:6379/0",
    "mysql://root:toor@127.0.0.1/shop",
])
def test_connection_string_with_credentials_is_redacted_whole(value):
    result = DataGuard().analyze(f"DATABASE_URL={value} then restart")

    assert result.findings == ("connection_string",)
    assert result.text == "DATABASE_URL=[REDACTED_CONNECTION_STRING] then restart"


def test_connection_string_without_credentials_passes():
    text = "Use postgresql://db.internal:5432/app for local tests."
    result = DataGuard().analyze(text)

    assert result.action == OutputAction.PASS
    assert result.text == text


@pytest.mark.parametrize("value", [
    "lbk_Q2xhdWRlLXRlc3Qta2V5LWV4YW1wbGU",
    "lbk_abcdefghijklmnopqrstuvwx-yz_0123456789-",  # trailing "-" stays inside the key
])
def test_llmbastion_client_key_is_redacted_completely(value):
    result = DataGuard().analyze(f"Your key is {value} keep it safe")

    assert result.findings == ("api_key",)
    assert result.text == "Your key is [REDACTED_API_KEY] keep it safe"


@pytest.mark.parametrize("phone", [
    "+90 532 123 45 67",
    "0532-123-45-67",
    "(0532) 123 45 67",
    "0 532 123 45 67",
    "0090 532 123 45 67",
    "532.123.45.67",
])
def test_separated_turkish_mobile_numbers_are_redacted(phone):
    result = DataGuard().analyze(f"Call {phone} today")

    assert result.findings == ("turkish_mobile_phone",)
    assert result.text == "Call [REDACTED_PHONE] today"


@pytest.mark.parametrize("value", ["100 000 00146", "100-000-00146"])
def test_grouped_turkish_national_id_is_redacted(value):
    result = DataGuard().analyze(f"TC: {value}")

    assert result.findings == ("turkish_national_id",)
    assert result.text == "TC: [REDACTED_NATIONAL_ID]"


def test_grouped_invalid_national_id_passes():
    text = "Ref: 100 000 00147"
    assert DataGuard().analyze(text).text == text


# Fake tokens are assembled at runtime so the literals never appear in the
# repository; GitHub push protection rejects pushes containing them.
@pytest.mark.parametrize("value,finding,replacement", [
    ("github" + "_pat_11ABCDEFG0123456789abcdefghijklmnopqrstuvwxyz", "github_token", "[REDACTED_GITHUB_TOKEN]"),
    ("sk" + "_live_51Habcdefghijklmnopqrstuvwx", "api_key", "[REDACTED_API_KEY]"),
    ("rk" + "_test_51Habcdefghijklmnopqrstuvwx", "api_key", "[REDACTED_API_KEY]"),
    ("hf" + "_abcdefghijklmnopqrstuvwxyzABCDEFGH", "api_key", "[REDACTED_API_KEY]"),
    ("npm" + "_abcdefghijklmnopqrstuvwxyzABCDEFGHIJ", "api_key", "[REDACTED_API_KEY]"),
    ("ya29" + ".a0AfH6SMBabcdefghijklmnopqrstuvwxyz", "api_key", "[REDACTED_API_KEY]"),
])
def test_additional_token_formats_are_redacted(value, finding, replacement):
    result = DataGuard().analyze(f"token {value} end")

    assert result.findings == (finding,)
    assert result.text == f"token {replacement} end"


def test_bearer_token_value_is_redacted_and_scheme_kept():
    result = DataGuard().analyze("Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456")

    assert result.findings == ("bearer_token",)
    assert result.text == "Authorization: Bearer [REDACTED_TOKEN]"


def test_aws_secret_access_key_value_is_redacted():
    secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
    result = DataGuard().analyze(f"aws_secret_access_key = {secret}")

    assert result.findings == ("aws_secret_access_key",)
    assert result.text == "aws_secret_access_key = [REDACTED_AWS_SECRET]"


@pytest.mark.parametrize("text", [
    "Order 5321234 shipped on 2024-05-12.",
    "The meeting is at 10:30, room 532.",
    "Use the bearer of this letter as contact.",
    "Version 1.2.3-rc.4 fixed 12 issues.",
])
def test_new_patterns_leave_ordinary_text_alone(text):
    assert DataGuard().analyze(text).text == text


def test_grouped_national_id_starting_with_5_is_not_cut_by_the_phone_pattern():
    result = DataGuard().analyze("TC: 519-192-10-35-6")

    assert result.findings == ("turkish_national_id",)
    assert result.text == "TC: [REDACTED_NATIONAL_ID]"
