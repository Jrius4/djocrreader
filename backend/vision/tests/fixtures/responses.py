"""Recorded GLM-OCR responses, so no test ever calls a GPU.

The markdown bodies are the shapes the model actually returns for these
documents: a fenced block, ALL-CAPS labels, a pipe table on the licence, and an
MRZ on the ID. The MRZ specimens are the ICAO 9303 reference examples, whose
check digits are known-good — a test that "passes" against an invented MRZ
would only prove the decoder agrees with itself.
"""

# ICAO 9303 TD1 reference specimen (identity card).
TD1_LINES = [
    "I<UTOD231458907<<<<<<<<<<<<<<<",
    "7408122F1204159UTO<<<<<<<<<<<6",
    "ERIKSSON<<ANNA<MARIA<<<<<<<<<<",
]

# ICAO 9303 TD3 reference specimen (passport).
TD3_LINES = [
    "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<",
    "L898902C36UTO7408122F1204159ZE184226B<<<<<10",
]

NATIONAL_ID_MARKDOWN = """```markdown
# REPUBLIC OF UGANDA
## NATIONAL IDENTITY CARD

**Surname:** OKELLO
**Given Names:** JOHN PAUL
**ID No:** CM90012345ABCD
**Date of Birth:** 12/08/1974
**Sex:** M
**Date of Issue:** 03/01/2019

{td1_0}
{td1_1}
{td1_2}
```""".format(td1_0=TD1_LINES[0], td1_1=TD1_LINES[1], td1_2=TD1_LINES[2])

# The same card, but the printed ID number disagrees with the verified MRZ.
NATIONAL_ID_MISMATCH_MARKDOWN = NATIONAL_ID_MARKDOWN.replace(
    "**ID No:** CM90012345ABCD", "**ID No:** CM90099999ZZZZ"
)

DRIVERS_LICENSE_MARKDOWN = """DRIVING PERMIT
REPUBLIC OF KENYA

| Field | Value |
| --- | --- |
| Full Name: MWANGI PETER | Class: B |
| License No: DL0099887 | Expiry Date: 14/06/2029 |

Date of Birth: 22/11/1988
Address: P.O. Box 4471, Nairobi
"""

# No MRZ, no colons — every value has to come from the keyword parsers.
STACKED_LABELS_MARKDOWN = """NATIONAL IDENTITY CARD
SURNAME
NAKATO
GIVEN NAMES
SARAH
DATE OF BIRTH
07/02/1995
"""

EMPTY_FENCE_MARKDOWN = "```markdown\n```"


def chat_response(markdown, prompt_tokens=1180, completion_tokens=96,
                  logprobs=None):
    """A vLLM /v1/chat/completions body carrying `markdown`."""
    choice = {
        "index": 0,
        "message": {"role": "assistant", "content": markdown},
        "finish_reason": "stop",
    }
    if logprobs is not None:
        choice["logprobs"] = {
            "content": [{"token": "x", "logprob": value} for value in logprobs]
        }
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "model": "glm-ocr",
        "choices": [choice],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }
