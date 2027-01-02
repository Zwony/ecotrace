"""Access to the Google Gemini API, used by the optional AI features."""

# Google points this alias at the current stable Flash model, so the feature
# does not stop working when one model version is retired.
GEMINI_MODEL = "gemini-flash-latest"


def generate_text(api_key, prompt):
    """Sends one prompt to Gemini and returns the text of the reply.

    Raises:
        ImportError: If the ``google-genai`` package is not installed.
        Exception: Any error reported by the API client.
    """
    try:
        from google import genai
    except ImportError as e:
        raise ImportError(
            "AI features require 'google-genai'. Run: pip install --upgrade ecotrace[ai]"
        ) from e
    client = genai.Client(api_key=api_key)  # Closes its connection when freed, so keep a reference
    response = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
    return response.text or ""
