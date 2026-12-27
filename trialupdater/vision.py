"""Optional: read a trial screenshot a physician sent, using Claude's vision.

Only runs when ANTHROPIC_API_KEY is set. Without it (or if anything goes
wrong) the screenshot goes to the admin review queue instead, so nothing is
ever lost and nothing is ever guessed.
"""
import base64
import json
import logging

from . import config

log = logging.getLogger("trialupdater.vision")

SCHEMA = {
    "type": "object",
    "properties": {
        "nct_id": {"type": "string", "description": "NCT number exactly as printed, or empty string"},
        "trial_name": {"type": "string", "description": "Trial acronym or short name as printed, or empty string"},
        "protocol_id": {"type": "string", "description": "Sponsor or cooperative-group protocol number as printed, or empty string"},
        "title": {"type": "string", "description": "Study title as printed, or empty string"},
    },
    "required": ["nct_id", "trial_name", "protocol_id", "title"],
    "additionalProperties": False,
}

PROMPT = (
    "This image was texted by a physician to tell us about a clinical trial that is open at "
    "their center. It may be a screenshot of a trial listing, a flyer, a slide or an email. "
    "Copy out the identifiers that are actually visible: the NCT number, the trial's acronym or "
    "short name, the protocol number, and the study title. Use an empty string for anything "
    "that is not visible. Copy text exactly; do not infer or complete identifiers from memory."
)


def extract_trial(image_bytes, media_type):
    """Return {'nct_id','trial_name','protocol_id','title'} or None if it could not be read."""
    if not config.vision_configured() or not image_bytes:
        return None
    try:
        import anthropic
    except ImportError:
        log.warning("anthropic package is not installed; screenshot goes to review")
        return None

    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, timeout=45.0, max_retries=1)
    try:
        response = client.beta.messages.create(
            model=config.VISION_MODEL,
            max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": base64.standard_b64encode(image_bytes).decode("utf-8"),
                    }},
                    {"type": "text", "text": PROMPT},
                ],
            }],
        )
    except anthropic.AuthenticationError:
        log.error("Anthropic API key was rejected; screenshot goes to review")
        return None
    except anthropic.RateLimitError:
        log.warning("Anthropic rate limit hit; screenshot goes to review")
        return None
    except anthropic.APIStatusError as exc:
        log.warning("Anthropic API error %s; screenshot goes to review", exc.status_code)
        return None
    except anthropic.APIConnectionError:
        log.warning("Could not reach the Anthropic API; screenshot goes to review")
        return None

    if response.stop_reason != "end_turn":      # refusal, max_tokens, schema failure...
        log.warning("Screenshot read stopped with %s; goes to review", response.stop_reason)
        return None
    try:
        text = next(block.text for block in reversed(response.content) if block.type == "text")
        data = json.loads(text)
    except (StopIteration, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    cleaned = {key: str(data.get(key) or "").strip() for key in SCHEMA["properties"]}
    return cleaned if any(cleaned.values()) else None
