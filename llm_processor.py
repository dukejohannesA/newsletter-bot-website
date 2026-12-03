"""
LLM processor — uses Groq (Llama) to parse newsletters and generate message drafts.
"""

from groq import Groq


def create_groq_client(api_key: str) -> Groq:
    """Create a Groq client."""
    return Groq(api_key=api_key)


def process_newsletter(
    client: Groq,
    model: str,
    sender_name: str,
    emails: list[dict],
    custom_instructions: str,
    drafts_count: int = 3,
) -> dict:
    """Process a newsletter's emails and generate draft messages.

    Returns a dict with 'full_content' (complete extraction) and 'drafts' (list of formatted messages).
    """
    # Combine all emails from this sender into one block
    email_content = ""
    for i, em in enumerate(emails, 1):
        email_content += f"\n{'='*60}\n"
        email_content += f"EMAIL {i}: {em['subject']}\n"
        email_content += f"Date: {em['date']}\n"
        email_content += f"{'='*60}\n"
        email_content += em["body"][:8000]  # Cap per email to stay within context
        if em["links"]:
            email_content += "\n\nLINKS FOUND:\n"
            for link in em["links"][:10]:
                email_content += f"  - {link}\n"

    # Step 1: Extract all information
    extraction_prompt = f"""You are a newsletter analyst. Analyse the following newsletter email(s) from "{sender_name}" and extract ALL valuable information.

CUSTOM INSTRUCTIONS FOR THIS NEWSLETTER:
{custom_instructions}

EXTRACT THE FOLLOWING:
1. HEADLINES — every headline or key story title
2. KEY STATISTICS & NUMBERS — every figure, percentage, amount, date, or data point mentioned
3. IMPORTANT LINKS — the most valuable URLs with brief descriptions of what they lead to
4. MAIN STORIES — a paragraph summary of each major story or section
5. ACTIONABLE INSIGHTS — anything the reader should know, do, or follow up on
6. QUOTES — any notable quotes from people mentioned

Be thorough. Do not skip any data, number, or link. This extraction is the full record.

NEWSLETTER CONTENT:
{email_content}"""

    extraction_response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": extraction_prompt}],
        temperature=0.3,
        max_tokens=4000,
    )
    full_extraction = extraction_response.choices[0].message.content

    # Step 2: Generate draft messages
    drafts_prompt = f"""Based on the following newsletter extraction from "{sender_name}", create {drafts_count} different Telegram message drafts.

Each draft should contain the same core information but formatted differently:

**DRAFT 1 — Bullet-point summary**
Short, scannable bullet points. Headlines first, then key numbers, then links. Quick to read in 30 seconds.

**DRAFT 2 — Narrative summary**
A flowing, readable paragraph format. Tell the story of what this newsletter covered. Good for sharing in a group chat where people want context.

**DRAFT 3 — Detailed briefing**
The most comprehensive version. Includes all headlines, all statistics, all links, and brief commentary on why each matters. For when the reader wants the full picture without opening the original email.

RULES FOR ALL DRAFTS:
- Start each draft with a bold header: the newsletter name and date
- Use Telegram markdown formatting (bold with *, italic with _, code with `)
- Include the most important links as clickable URLs
- Keep each draft self-contained — it should make sense on its own
- End each draft with "Source: {sender_name}"
- Separate each draft clearly with a divider line

NEWSLETTER EXTRACTION:
{full_extraction}"""

    drafts_response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": drafts_prompt}],
        temperature=0.7,
        max_tokens=6000,
    )
    drafts_text = drafts_response.choices[0].message.content

    # Split drafts by the divider
    drafts = split_drafts(drafts_text, drafts_count)

    return {
        "sender_name": sender_name,
        "full_extraction": full_extraction,
        "drafts": drafts,
        "email_count": len(emails),
        "subjects": [em["subject"] for em in emails],
    }


def split_drafts(drafts_text: str, expected_count: int) -> list[str]:
    """Split the LLM's draft output into individual drafts."""
    # Try splitting by common patterns
    drafts = []

    # Try splitting by "DRAFT X" or "Draft X" headers
    import re

    parts = re.split(
        r"\n*(?:\*{2,})?(?:DRAFT|Draft)\s*\d+[:\s—\-–]*(?:\*{2,})?\s*(?:[—\-–]\s*)?",
        drafts_text,
    )
    parts = [p.strip() for p in parts if p.strip()]

    if len(parts) >= expected_count:
        drafts = parts[:expected_count]
    elif "---" in drafts_text:
        parts = drafts_text.split("---")
        parts = [p.strip() for p in parts if p.strip()]
        drafts = parts[:expected_count]
    else:
        # Can't split cleanly — return the whole thing as one draft
        drafts = [drafts_text]

    # Pad if we got fewer than expected
    while len(drafts) < expected_count:
        drafts.append(drafts[0] if drafts else drafts_text)

    return drafts
