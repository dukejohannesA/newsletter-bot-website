"""
LLM Processor - Uses Groq API to process newsletter content
Two-step process: (1) Extract key info, (2) Generate share drafts

Body cap and total cap are tuned for Groq's free-tier TPM limits.
If a request is still too large, the bot auto-truncates and retries once.
"""

import os
import json
import re
from groq import Groq

# Groq free tier has an ~8K tokens-per-minute limit on some models.
# 1 token ≈ 4 chars, so we keep the combined newsletter body well under
# that to leave room for the prompt instructions and response.
BODY_CAP_PER_EMAIL = 4000      # chars per individual email body
TOTAL_CONTENT_CAP  = 12000     # chars for ALL emails combined
RETRY_CONTENT_CAP  = 6000      # if first attempt gets 413, retry with this


def get_groq_client():
    """Initialize Groq client"""
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY environment variable not set")
    return Groq(api_key=api_key)


def _build_content(emails, body_cap, total_cap):
    """
    Build combined_content and links_text from emails,
    respecting per-email and total caps.
    Returns (combined_content, links_text, email_count).
    """
    combined_content = ""
    all_links = []
    email_count = len(emails)

    for em in emails:
        subject = em.get("subject", "No subject")
        body = em.get("body", "")[:body_cap]
        raw_links = em.get("links", [])[:10]

        entry = f"\n--- Email: {subject} ---\n{body}\n"

        # Enforce total cap: if adding this email would exceed it, truncate
        if len(combined_content) + len(entry) > total_cap:
            remaining = total_cap - len(combined_content)
            if remaining > 200:  # only add if there's meaningful space left
                combined_content += entry[:remaining] + "\n[...truncated...]\n"
            break
        combined_content += entry

        # Links can be plain URL strings or dicts with url/text keys — normalise
        for link in raw_links:
            if isinstance(link, str):
                all_links.append({"url": link, "text": "Link"})
            elif isinstance(link, dict):
                all_links.append(link)

    # Deduplicate links
    seen = set()
    unique_links = []
    for link in all_links:
        url = link.get("url", "") if isinstance(link, dict) else str(link)
        if url and url not in seen:
            seen.add(url)
            unique_links.append(link)

    links_text = "\n".join(
        [f"- {l.get('text', 'Link')}: {l.get('url', '')}" for l in unique_links[:15]]
    )

    return combined_content, links_text, email_count


def _make_extraction_prompt(sender_name, combined_content, links_text, email_count, custom_instructions):
    return f"""You are an analyst processing newsletters for a Namibian professional audience.

SENDER: {sender_name}
NUMBER OF EMAILS: {email_count}
{f"SPECIAL INSTRUCTIONS: {custom_instructions}" if custom_instructions else ""}

NEWSLETTER CONTENT:
{combined_content}

AVAILABLE LINKS:
{links_text}

TASK: Extract the key information from this newsletter. Be precise and factual.

Respond in EXACTLY this format (no markdown tables, no extra sections):

WHAT HAPPENED:
(2-3 sentences summarising the main news/announcements/updates. Be specific with names, numbers, dates.)

WHY IT MATTERS:
(1-2 sentences on why this matters globally or for the industry. What is the significance?)

LOCAL ANGLE:
(1-2 sentences on how this connects to Namibia, Southern Africa, or the African continent. If the newsletter is already Africa-focused, highlight the specific Namibian relevance. If there is no direct local connection, explain why a Namibian professional should still care.)

KEY NUMBERS:
(List 3-5 specific statistics, figures, percentages, or data points from the newsletter. Use bullet points with a dash. If fewer than 3 exist, list what is available.)

TOP LINKS:
(List up to 4 of the most meaningful links from the newsletter. Format each as: Title - URL. Pick links that add the most value for someone wanting to go deeper.)
"""


def process_newsletter(sender_name, emails, custom_instructions="", model=None):
    """
    Process newsletter emails from a sender using Groq LLM.
    Returns dict with 'extraction' and 'drafts' (quick_share + deep_share).

    If the first attempt hits a 413 (request too large), it auto-truncates
    to RETRY_CONTENT_CAP and tries once more.
    """
    if not model:
        model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

    client = get_groq_client()

    # Build content with normal caps
    combined_content, links_text, email_count = _build_content(
        emails, BODY_CAP_PER_EMAIL, TOTAL_CONTENT_CAP
    )

    # ============================================================
    # STEP 1: EXTRACTION (temp=0.3 for factual accuracy)
    # ============================================================
    extraction_prompt = _make_extraction_prompt(
        sender_name, combined_content, links_text, email_count, custom_instructions
    )

    extraction = _call_llm_with_retry(
        client, model, extraction_prompt, emails, sender_name,
        custom_instructions, temperature=0.3, max_tokens=3000, step_name="Extraction"
    )

    # ============================================================
    # STEP 2: GENERATE SHARE DRAFTS (temp=0.7 for natural tone)
    # ============================================================
    drafts_prompt = f"""You are helping a Namibian professional create shareable content from a newsletter digest.

SENDER: {sender_name}
HERE IS THE EXTRACTED INFORMATION:
{extraction}

TASK: Write TWO draft messages that this person can copy-paste and share directly in their communities (WhatsApp groups, Telegram channels, etc).

IMPORTANT FORMATTING RULES:
- Do NOT use markdown tables (they break on mobile)
- Do NOT use asterisks for bold (use CAPS for emphasis if needed)
- Use plain text with emoji for visual structure
- Keep it conversational and natural, like you are texting a smart friend
- Include a local angle (Namibia/Africa) where relevant

Write EXACTLY two drafts in this format:

QUICK SHARE:
(3-5 lines maximum. Punchy, conversational, WhatsApp-ready. Start with an emoji and a hook. Include the most important takeaway and why it matters locally. End with a question or call to engage. This should feel like a quick forward to a group chat.)

DEEP SHARE:
(10-15 lines. Full breakdown for people who want context. Structure it naturally with emoji as section markers. Cover: what happened, why it matters, the local angle, key numbers, and include the best links. End with a discussion prompt that invites responses. This should feel like a well-informed friend breaking something down for the group.)
"""

    try:
        drafts_response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": drafts_prompt}],
            temperature=0.7,
            max_tokens=4000
        )
        drafts_text = drafts_response.choices[0].message.content
        print(f"  [LLM] Drafts generated for {sender_name}", flush=True)
    except Exception as e:
        print(f"  [LLM] Drafts generation failed for {sender_name}: {type(e).__name__}: {e}", flush=True)
        raise

    # Parse drafts
    quick_share, deep_share = split_drafts(drafts_text)

    return {
        "extraction": extraction,
        "quick_share": quick_share,
        "deep_share": deep_share,
        "email_count": email_count,
        "sender_name": sender_name
    }


def _call_llm_with_retry(client, model, prompt, emails, sender_name,
                          custom_instructions, temperature, max_tokens, step_name):
    """
    Call the LLM. If it returns a 413 (too large), rebuild the prompt
    with a smaller content cap and retry once.
    """
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature,
            max_tokens=max_tokens
        )
        result = response.choices[0].message.content
        print(f"  [LLM] {step_name} complete for {sender_name}", flush=True)
        return result

    except Exception as e:
        error_str = str(e)

        # Check for 413 / "too large" errors — retry with smaller content
        if "413" in error_str or "too large" in error_str.lower() or "Request too large" in error_str:
            print(f"  [LLM] {step_name} too large for {sender_name}, retrying with smaller payload...", flush=True)

            # Rebuild with aggressive truncation
            combined_content, links_text, email_count = _build_content(
                emails, RETRY_CONTENT_CAP // max(len(emails), 1), RETRY_CONTENT_CAP
            )
            retry_prompt = _make_extraction_prompt(
                sender_name, combined_content, links_text, email_count, custom_instructions
            )

            try:
                response = client.chat.completions.create(
                    model=model,
                    messages=[{"role": "user", "content": retry_prompt}],
                    temperature=temperature,
                    max_tokens=max_tokens
                )
                result = response.choices[0].message.content
                print(f"  [LLM] {step_name} complete for {sender_name} (after truncation)", flush=True)
                return result
            except Exception as retry_e:
                print(f"  [LLM] {step_name} retry also failed for {sender_name}: {retry_e}", flush=True)
                raise retry_e

        # Not a size error — raise as-is
        print(f"  [LLM] {step_name} failed for {sender_name}: {type(e).__name__}: {e}", flush=True)
        raise


def split_drafts(text):
    """Split LLM output into quick_share and deep_share drafts."""
    quick_share = ""
    deep_share = ""

    # Try to split on QUICK SHARE and DEEP SHARE headers
    quick_match = re.search(r'QUICK\s*SHARE\s*:?\s*\n(.*?)(?=DEEP\s*SHARE|$)', text, re.DOTALL | re.IGNORECASE)
    deep_match = re.search(r'DEEP\s*SHARE\s*:?\s*\n(.*?)$', text, re.DOTALL | re.IGNORECASE)

    if quick_match:
        quick_share = quick_match.group(1).strip()
    if deep_match:
        deep_share = deep_match.group(1).strip()

    # Fallback: if parsing failed, split roughly in half
    if not quick_share and not deep_share:
        lines = text.strip().split('\n')
        mid = len(lines) // 3
        quick_share = '\n'.join(lines[:mid]).strip()
        deep_share = '\n'.join(lines[mid:]).strip()
    elif not quick_share:
        quick_share = deep_share[:200] + "..."
    elif not deep_share:
        deep_share = quick_share

    return quick_share, deep_share
