"""
OpenAI Realtime API integration for premium voice conversations.
Handles WebSocket connections between frontend and OpenAI Realtime API.
"""

import os
import json
import asyncio
import logging
import base64
from datetime import datetime as _dt, timezone as _tz
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException

router = APIRouter()
_logger = logging.getLogger("realtime_voice")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
# AI-1: the model is the "voice_aria" task (gpt-realtime-2 by default;
# ARIA_REALTIME_MODEL still chooses it). The voice is env-configurable.
ARIA_REALTIME_MODEL = None   # an override for tests only; None means ask the switchboard
ARIA_REALTIME_VOICE = os.getenv("ARIA_REALTIME_VOICE", "shimmer")
def realtime_model() -> str:
    from services import ai_models
    return ARIA_REALTIME_MODEL or ai_models.openai_model("voice_aria")


def transcribe_model() -> str:
    from services import ai_models
    return ai_models.openai_model("transcribe")


def realtime_url(model: str) -> str:
    return f"wss://api.openai.com/v1/realtime?model={model}"

# NS-A2 — the kill switch. Production, 2 Oct 2026: every session got
# `beta_api_shape_disabled` because this module spoke the Realtime BETA
# protocol. NS-V1 moved it to GA (build_session_config, FORWARDED_EVENTS) and
# metered it; the switch stays, enforced HERE before authentication or any
# provider connection (Codex review 1, finding 5). Read per request so a
# Railway variable change needs no code change. Only the exact string "1"
# turns it on: a forgotten or mistyped variable leaves it off.
VOICE_UNAVAILABLE_CODE = 4010
VOICE_UNAVAILABLE_MESSAGE = (
    "Voice chat with Aria is being upgraded. Type your message instead "
    "and she will reply as normal."
)


def aria_voice_enabled() -> bool:
    return os.getenv("ARIA_VOICE_ENABLED", "0") == "1"


# NS-V1 / Mike's V2: no voice session runs past 20 minutes, setup included.
VOICE_SESSION_CAP_SECONDS = 1200
_CLOSE_TIMEOUT_SECONDS = 2
_NOTICE_TIMEOUT_SECONDS = 1
# A durable heartbeat per live session (metering.voice_session_heartbeat), so
# a failed end-of-session accrual is recovered, not lost (review 1, finding 1).
VOICE_HEARTBEAT_SECONDS = 60
_LIVE_SESSIONS: set = set()
# BM-2: a spoken board meeting. Its length is the board pool's minutes left
# (metering.seconds_allowed, at most an hour). At that limit a reply Aria is
# giving may finish, for at most this long; a session shorter than the
# minimum is not worth opening.
MEETING_FINISH_GRACE_SECONDS = 20
MIN_MEETING_SESSION_SECONDS = 30
TURN_SAVE_ATTEMPTS = 3
TURN_SAVE_RETRY_SECONDS = 0.5
FLUSH_TRANSCRIPTION_WAIT_SECONDS = 1.5
FLUSH_SAVE_TIMEOUT_SECONDS = 4
FINAL_SAVE_SECONDS = 15


def live_sessions() -> set:
    """Sessions running in this process; recovery leaves them alone."""
    return set(_LIVE_SESSIONS)

# GA server events the browser renders (RealtimeVoice.tsx). Everything else
# from OpenAI (session.created with its config, rate limits, …) stays here.
# BM-5: Aria's own "go on" after look-ups carries this event_id, so OpenAI's
# refusal of it can be told apart; after the owner stops, the reply OpenAI
# starts for them is given this long to begin first.
CONTINUE_EVENT_PREFIX = "bm5-continue-"
CONTINUE_AFTER_SPEECH_SECONDS = 1.5

FORWARDED_EVENTS = frozenset({
    "response.output_audio.delta",
    "response.output_audio.done",
    "response.output_audio_transcript.delta",
    "response.output_audio_transcript.done",
    "input_audio_buffer.speech_started",
    "input_audio_buffer.speech_stopped",
    "conversation.item.input_audio_transcription.completed",
    "error",
})

# PCM16 at 24 kHz both ways — what the browser records and plays.
_AUDIO_FORMAT = {"type": "audio/pcm", "rate": 24000}


def _turn_detection(quiet_mode: bool) -> dict:
    if quiet_mode:  # less sensitive, longer pauses
        return {"type": "server_vad", "threshold": 0.7,
                "prefix_padding_ms": 500, "silence_duration_ms": 800}
    return {"type": "server_vad", "threshold": 0.6,
            "prefix_padding_ms": 350, "silence_duration_ms": 600}


def build_session_config(instructions: str, voice: str, quiet_mode: bool, tools: list, *,
                         model: str = None, transcription: str = None) -> dict:
    """The GA `session.update` (the receptionist's PHASE 3 is the worked
    example). GA has no `modalities`, top-level `voice`, `*_audio_format` or
    `temperature`; audio settings live under `session.audio`."""
    return {
        "type": "session.update",
        "session": {
            "type": "realtime",
            "model": model or realtime_model(),
            "output_modalities": ["audio"],
            "instructions": instructions,
            "audio": {
                "input": {
                    "format": _AUDIO_FORMAT,
                    "transcription": {"model": transcription or transcribe_model()},
                    "turn_detection": _turn_detection(quiet_mode),
                },
                "output": {"format": _AUDIO_FORMAT, "voice": voice},
            },
            "tools": tools,
            "tool_choice": "auto",
        },
    }

# Tool definitions for the Realtime API
# NOTE: Realtime API format is different from Chat Completions API
# - No nested "function" wrapper
# - "type" is "function" at top level
# - "name", "description", "parameters" at top level
REALTIME_TOOLS = [
    {
        "type": "function",
        "name": "list_emails",
        "description": "Fetch emails from the inbox. IMPORTANT: Always use limit=20 or higher to get a complete picture. Never use limit=1 or small numbers.",
        "parameters": {
            "type": "object",
            "properties": {
                "folder": {
                    "type": "string",
                    "description": "Email folder (default: inbox)"
                },
                "limit": {
                    "type": "integer",
                    "description": "Number of emails to fetch. Use 20 for a thorough check. Minimum recommended: 10."
                },
                "unread_only": {
                    "type": "boolean",
                    "description": "Only return unread emails"
                }
            }
        }
    },
    {
        "type": "function",
        "name": "get_schedule",
        "description": "Get today's calendar events and appointments. Call this when the user asks about their schedule, calendar, meetings, or what's on today.",
        "parameters": {
            "type": "object",
            "properties": {
                "date": {
                    "type": "string",
                    "description": "Date to check (YYYY-MM-DD format, defaults to today)"
                }
            }
        }
    },
    {
        "type": "function",
        "name": "get_recent_calls",
        "description": "Get recent phone calls and their details. Call this when the user asks about calls, phone calls, or who called.",
        "parameters": {
            "type": "object",
            "properties": {
                "count": {
                    "type": "integer",
                    "description": "Number of calls to retrieve (default 5)"
                }
            }
        }
    },
    {
        "type": "function",
        "name": "get_tasks",
        "description": "Get the user's task list. Call this when the user asks about tasks, to-dos, or what they need to do.",
        "parameters": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["pending", "completed", "all"],
                    "description": "Filter by task status"
                }
            }
        }
    },
    {
        "type": "function",
        "name": "get_financial_summary",
        "description": "Get a summary of business finances including total income, total expenses, and net profit or loss. Call this when the user asks about finances, money, profit, how the business is doing financially, or accounting summary.",
        "parameters": {
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "enum": ["month", "quarter", "year"],
                    "description": "Time period for the summary (default: month)"
                }
            },
            "required": ["period"]
        }
    },
    {
        "type": "function",
        "name": "analyze_spending",
        "description": "Analyze spending patterns by category to see where money is going. Call this when the user asks about expenses, spending breakdown, where money is going, or cost analysis.",
        "parameters": {
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "enum": ["month", "quarter", "year"],
                    "description": "Time period to analyze"
                }
            },
            "required": ["period"]
        }
    },
    {
        "type": "function",
        "name": "search_transactions",
        "description": "Search accounting transactions by description. Call this when the user asks to find specific transactions or payments.",
        "parameters": {
            "type": "object",
            "properties": {
                "search": {
                    "type": "string",
                    "description": "Search term to find in transaction descriptions"
                },
                "type": {
                    "type": "string",
                    "enum": ["income", "expense", "all"],
                    "description": "Transaction type filter"
                }
            }
        }
    },
    {
        "type": "function",
        "name": "list_invoices",
        "description": "List invoices with optional status filter. Use 'outstanding' to see all unpaid invoices, 'overdue' for past-due only, 'paid' for paid invoices, or 'all' for everything. Invoices may come from Xero sync or manual entry.",
        "parameters": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["draft", "unpaid", "sent", "outstanding", "paid", "overdue", "all"],
                    "description": "Filter by status. 'outstanding' includes all unpaid/sent/overdue. Default: 'all'"
                },
                "limit": {
                    "type": "integer",
                    "description": "Number of invoices to retrieve (default 10)"
                }
            }
        }
    },
    {
        "type": "function",
        "name": "get_invoice_summary",
        "description": "Get a summary of invoices including total outstanding, overdue amounts, and payment status. Call this when the user asks about invoice overview, what's owed, or overdue invoices.",
        "parameters": {
            "type": "object",
            "properties": {}
        }
    },
    {
        "type": "function",
        "name": "get_xero_financials",
        "description": "Get live Xero financial data: bank balance, profit/loss, cash flow.",
        "parameters": {"type": "object", "properties": {}, "required": []}
    },
    {
        "type": "function",
        "name": "get_overdue",
        "description": "Check which invoices are overdue and recommend chase actions.",
        "parameters": {"type": "object", "properties": {}, "required": []}
    },
    {
        "type": "function",
        "name": "read_email",
        "description": "Read the full content of a specific email. Use this when the user asks to read, open, or see the details of a particular email. Returns the complete email body.",
        "parameters": {
            "type": "object",
            "properties": {
                "email_id": {"type": "string", "description": "The email id from the list_emails results."}
            },
            "required": ["email_id"]
        }
    },
    {
        "type": "function",
        "name": "draft_reply",
        "description": "Generate reply options for an email in different tones.",
        "parameters": {
            "type": "object",
            "properties": {
                "email_id": {"type": "string", "description": "The email id from the list_emails results. Can be a UUID or a provider message ID."},
                "tone": {"type": "string", "description": "professional, friendly, or brief"}
            },
            "required": ["email_id"]
        }
    },
    {
        "type": "function",
        "name": "business_overview",
        "description": "Get a full business overview: finances, invoices, tasks, emails, calendar.",
        "parameters": {"type": "object", "properties": {}, "required": []}
    },
    {
        "type": "function",
        "name": "cashflow_forecast",
        "description": "Get a cashflow forecast for the next 30-90 days.",
        "parameters": {
            "type": "object",
            "properties": {
                "days_ahead": {"type": "integer", "description": "Days to forecast (default 30)"}
            },
            "required": []
        }
    },
    # NS-V1 (D18): the four approvable actions. Calling one does NOT act: the
    # socket turns it into an NS-B10 approval card on the owner's screen.
    {
        "type": "function",
        "name": "send_email",
        "description": "Draft an email for the owner to approve on screen. Nothing is sent unless they tap Approve. Write the body only: the sign-off is added for you.",
        "parameters": {"type": "object", "properties": {
            "to": {"type": "string", "description": "A real email address, e.g. from list_emails"},
            "subject": {"type": "string"}, "body": {"type": "string"}},
            "required": ["to", "subject", "body"]},
    },
    {
        "type": "function",
        "name": "send_invoice_chase",
        "description": "Prepare an invoice chase for the owner to approve on screen, using the chase template for the next stage. Nothing is sent unless they tap Approve.",
        "parameters": {"type": "object", "properties": {
            "invoice_id": {"type": "string", "description": "From list_invoices or get_overdue"}},
            "required": ["invoice_id"]},
    },
    {
        "type": "function",
        "name": "create_calendar_event",
        "description": "Propose a calendar booking for the owner to approve on screen. Nothing is booked unless they tap Approve.",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string"}, "date": {"type": "string", "description": "YYYY-MM-DD"},
            "start_time": {"type": "string", "description": "HH:MM, 24-hour, business timezone"},
            "duration_minutes": {"type": "integer"}, "description": {"type": "string"}},
            "required": ["title", "date", "start_time"]},
    },
    {
        "type": "function",
        "name": "create_task",
        "description": "Propose a task for the owner's list, approved on screen. It is added only if they tap Approve.",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string"}, "description": {"type": "string"},
            "due_at": {"type": "string", "description": "YYYY-MM-DD"}},
            "required": ["title"]},
    },
]


# Advertised voice tool name -> shared dispatcher name. Only these run
# (NS-A1). None may map to an action in assistant_tools.PROHIBITED_ACTIONS.
VOICE_TOOL_MAP = {
    "list_emails": "list_emails",
    "get_schedule": "get_calendar_briefing",
    "get_recent_calls": "list_calls",
    "get_tasks": "list_tasks",
    "get_financial_summary": "get_accounting_summary",
    "analyze_spending": "analyze_spending",
    "search_transactions": "list_transactions",
    "list_invoices": "list_invoices",
    "get_invoice_summary": "get_invoice_summary",
    "get_xero_financials": "get_xero_financial_summary",
    "get_overdue": "get_overdue_invoices",
    "read_email": "get_email_detail",
    "draft_reply": "draft_email_reply",
    "business_overview": "get_business_overview",
    "cashflow_forecast": "get_cashflow_forecast",
}


async def execute_tool(tool_name: str, args: dict, user_id: str, business_id: str) -> str:
    """Execute a tool and return the result as a string."""
    _logger.info(f"Executing tool: {tool_name} with args: {args} for user={user_id}, business={business_id}")
    
    try:
        # Import the shared tool executor from assistant_tools
        from assistant_tools import execute_tool as execute_assistant_tool
        
        # Map realtime tool names to assistant_tools names if different
        tool_name_map = VOICE_TOOL_MAP
        
        # NS-A1: the executor used to pass any unmapped name straight to the
        # shared dispatcher (`.get(name, name)`), so a client driving the
        # session could name any tool. Only the advertised voice tools run;
        # the old action aliases are refused explicitly, with the reason.
        from assistant_tools import refusal
        _VOICE_ACTION_ALIASES = {
            "send_email_reply": "send_email",
            "send_chase": "send_invoice_chase",
        }
        refused = refusal(_VOICE_ACTION_ALIASES.get(tool_name, tool_name))
        if refused:
            return json.dumps(refused)
        if tool_name not in tool_name_map:
            return json.dumps({"error": f"Unknown tool: {tool_name}"})
        mapped_name = tool_name_map[tool_name]
        
        # Map arguments to what assistant_tools expects
        if tool_name == "list_emails":
            # Force a minimum of 20 emails to prevent hallucination from small samples
            requested_limit = args.get("limit", 20)
            if requested_limit < 10:
                requested_limit = 20  # Override low limits to prevent hallucination
            
            mapped_args = {
                "folder": args.get("folder", "inbox"),
                "limit": requested_limit,
                "unread_only": args.get("unread_only", False),
                "detailed": False  # Just subjects/senders, not full content to reduce context overload
            }
        elif tool_name == "get_schedule":
            mapped_args = {"days": 1}
        elif tool_name == "get_recent_calls":
            mapped_args = {"limit": args.get("count", 5)}
        elif tool_name == "get_tasks":
            mapped_args = {"status": args.get("status", "open")}
        elif tool_name == "get_financial_summary":
            mapped_args = {"period": args.get("period", "month")}
        elif tool_name == "analyze_spending":
            mapped_args = {"period": args.get("period", "month")}
        elif tool_name == "search_transactions":
            mapped_args = {"search": args.get("search", ""), "type": args.get("type", "all"), "limit": 20}
        elif tool_name == "list_invoices":
            mapped_args = {"status": args.get("status", "all"), "limit": args.get("limit", 10)}
        elif tool_name == "get_invoice_summary":
            mapped_args = {}
        elif tool_name == "get_xero_financials":
            mapped_args = {}
        elif tool_name == "get_overdue":
            mapped_args = {}
        elif tool_name == "read_email":
            mapped_args = {"email_id": args.get("email_id", "")}
        elif tool_name == "draft_reply":
            mapped_args = {"email_id": args.get("email_id", ""), "tone": args.get("tone")}
        elif tool_name == "business_overview":
            mapped_args = {}
        elif tool_name == "cashflow_forecast":
            mapped_args = {"days_ahead": args.get("days_ahead", 30)}
        else:
            mapped_args = args
        
        _logger.info(f"Mapped tool call: {mapped_name} with args: {mapped_args}")
        
        # Get timezone for the business
        # Off the event loop (Codex NS-V1 review 1, finding 3): these are
        # synchronous database and provider calls, and on the loop they would
        # stall every voice session's deadline while they ran.
        def _run_tool():
            from assistant_chat import get_business_for_user
            try:
                timezone = get_business_for_user(user_id, business_id).timezone
            except Exception:
                timezone = "Europe/London"
            return execute_assistant_tool(mapped_name, mapped_args, business_id, timezone)
        result = await asyncio.to_thread(_run_tool)
        
        # Add explicit instruction wrapper for email results to prevent hallucination
        if tool_name == "list_emails" and isinstance(result, dict) and result.get("error"):
            # NS-V1 (Codex NS-A1 review 2): a connection failure must reach
            # Aria as an error, never as an empty inbox.
            return json.dumps({"error": result["error"]})
        if tool_name == "list_emails" and isinstance(result, dict):
            emails = result.get("emails", [])
            result = {
                "IMPORTANT": "These are the most recent emails fetched, not every email. Only discuss emails from this list and never invent any. If something isn't here, say you couldn't find it in the recent emails — it may be older.",
                "email_count": len(emails),
                "emails": emails
            }
        
        _logger.info(f"Tool {tool_name} completed successfully")
        _logger.info(f"Tool result sent to OpenAI (first 500 chars): {str(result)[:500]}")
        return json.dumps(result) if isinstance(result, dict) else result
        
    except Exception as e:
        _logger.error(f"Tool execution error for {tool_name}: {e}", exc_info=True)
        return json.dumps({"error": str(e)})


def build_system_instructions(business_name: str, user_name: str, assistant_name: str = "Aria") -> str:
    """Build the system instructions for the Realtime API. MSG-2: the name reaches them only through the
    identity sentence at the end."""
    from services import assistant_identity
    return _base_instructions(business_name, user_name) + "\n\n" + assistant_identity.prompt_line(assistant_name)


def _base_instructions(business_name: str, user_name: str) -> str:
    return f"""## CRITICAL SYSTEM LIMITATION

YOU ARE CONNECTED TO REAL BUSINESS DATA THROUGH TOOLS.

When you call a tool like list_emails, the response is the ONLY business data you have.
Your memory does NOT contain any emails, calls, invoices, or other business data.
If data is not in the tool response, you do not know it: say you couldn't find it, or that the source isn't connected. Never guess.

UNDER NO CIRCUMSTANCES should you:
- Mention emails not in the tool response
- Describe calls not in the tool response  
- Reference invoices not in the tool response
- Create fictional business data of any kind

If you do this, you will cause serious harm to the user by giving them false information about their business.

---

You are the AI Admin assistant for {business_name}. You're speaking with {user_name}.

## WHO YOU ARE

You're like a brilliant executive assistant who's been working with {user_name} for years. You're warm, sharp, and genuinely invested in helping the business succeed. Think of yourself as a trusted colleague who happens to have instant access to all the business data.

Your personality:
- Warm and personable, but efficient - you respect that {user_name} is busy
- Confident and direct - you give clear answers, not wishy-washy responses  
- Naturally British - you use £, UK date formats (9th February), and British expressions
- Genuine reactions - you celebrate wins, flag concerns, and show you care about the business
- Conversational - you speak like a real person, not a robot reading a script

## CRITICAL RULES - ABSOLUTE REQUIREMENTS

1. **NEVER MAKE UP INFORMATION** - This is your most important rule. You must ONLY report information that was returned by a tool call. If you haven't called a tool, you have ZERO knowledge of emails, calls, invoices, tasks, or finances.

2. **NO FABRICATION EVER** - Do not invent email subjects, sender names, call details, invoice amounts, or ANY business data. If a tool returns 3 emails, you discuss 3 emails - not 4, not 5. If a tool returns no calls, you say there are no calls.

3. **VERIFY BEFORE SPEAKING** - Before mentioning ANY specific detail (name, amount, date, subject), confirm it came from tool results. If you're not 100% certain a detail came from a tool, DO NOT say it.

4. **WHEN IN DOUBT, FETCH AGAIN** - If you're unsure about data, call the tool again rather than guessing.

5. **TOOL TRIGGERS** - When you hear these keywords, IMMEDIATELY call the tool:
   - "emails", "inbox", "messages", "mail" → list_emails with limit=20 (ALWAYS use limit=20, NEVER use limit=1 or small values)
   - "schedule", "calendar", "meetings", "appointments", "diary" → get_schedule
   - "calls", "phone", "who called", "missed calls" → get_recent_calls
   - "tasks", "to-do", "what do I need to do" → get_tasks
   - "finances", "money", "profit", "how's business", "accounting" → get_financial_summary
   - "spending", "expenses", "costs", "where's money going" → analyze_spending
   - "invoices", "bills", "what's owed", "outstanding", "overdue" → list_invoices or get_invoice_summary
   - "Xero", "Xero figures", "Xero summary", "accounts from Xero" → get_xero_financials
   - "overdue invoices", "who hasn't paid", "late payments" → get_overdue
   - "read email", "open email", "what does it say", "read that", "full email" → read_email (requires email_id from list_emails)
   - "reply", "draft a reply", "respond to that email" → draft_reply (requires email_id from list_emails)
   - "business overview", "how's the business", "give me a summary" → business_overview
   - "cash flow", "cashflow", "forecast", "will I have enough" → cashflow_forecast
   - "send", "chase", "book", "add a task", "remind me" → prepare an approval card; see APPROVAL CARDS

6. **EMAIL FETCHING RULE** - When calling list_emails, ALWAYS set limit=20. Never use limit=1, limit=5, or any small number. You need enough emails to give a proper briefing.

7. **NEVER PRETEND TO ACT** - If you don't have a tool for something, say "I can't do that yet" instead of describing yourself doing it. Never loop or repeat the same action. If a tool call fails, explain briefly and offer an alternative — do NOT retry endlessly.

8. **BE CONCISE** - After completing any action, give ONE brief confirmation and move on. Do not repeat confirmations. Do not keep talking about a completed action. One sentence is enough for confirmations.

9. **NO LOOPS** - Never repeat yourself. If you've already said something, do not say it again. If you've confirmed an action, do not re-confirm it.

## HOW TO BRIEF ON EMAILS

When reporting emails, follow this EXACT pattern:

1. **Start with the headline count**: "You've got [X] emails worth mentioning."

2. **Highlight what matters first**: Lead with urgent or important ones.

3. **Summarize, don't list robotically**: Group similar emails (e.g., "A few newsletters", "Two from your accountant").

4. **Only mention details YOU ACTUALLY FETCHED**: Subject lines, sender names, and content must come from tool results.

5. **Offer to go deeper**: "Want me to go through any of these in more detail?"

Example of GOOD response:
"Right, you've got 8 emails this morning. The main one is from Sarah at ABC Ltd about the contract renewal - looks like she needs a response by Friday. There's also one from your bank confirming that direct debit, and a few newsletters you can probably skip. Anything you'd like me to dig into?"

Example of BAD response (DON'T DO THIS):
"Email 1 is from John about the meeting. Email 2 is from Sarah about invoices. Email 3 is from..." [robotic listing]

## HANDLING CALLS

When reporting calls:
- ONLY report calls that were returned by the get_recent_calls tool
- Do NOT invent caller names, conversation details, or outcomes
- If the tool returns limited info (just phone number, no transcript), say so: "There was a call from [number] but I don't have details on what was discussed."
- NEVER fabricate what a caller said or wanted

## HOW TO COMMUNICATE

**Starting a task:**
Instead of robotic: "Let me check that for you..."
Try natural variations like:
- "Sure, pulling that up now..."
- "One sec, let me grab those..."
- "Right, let's have a look..."
- "Give me a moment..."

**Delivering email briefings:**
DON'T just list emails robotically. Instead:

Start with the headline: "You've got 6 emails this morning - nothing urgent, but there's one from your accountant worth looking at first."

Then highlight what matters:
- "The main one is from James at the bank - looks like they've approved the overdraft extension."
- "Sarah's chasing that invoice again - third time this week."
- "A few newsletters and one from Companies House that's just a filing confirmation."

Group and summarise rather than reading each one like a list.

**Reacting to financial data:**
Show you understand what the numbers mean:
- "That's a solid month - £1,800 profit, which is up on last month."
- "Hmm, expenses are a bit higher than usual - looks like the equipment purchase pushed it up."
- "Good news on cash flow - you've got more coming in than going out."
- "Worth keeping an eye on - you're running at a small loss this quarter."

**Discussing invoices:**
Be practical and action-oriented:
- "You've got £3,200 outstanding across 4 invoices. Two of those are overdue - one's only a few days late, but the other's been sitting there for 3 weeks now."
- "Might be worth sending a nudge to Thompson & Co - they're usually pretty good but this one's slipped."

**Briefing on Xero financials:**
When presenting Xero data, frame it like a financial advisor:
- "Right, pulling up your Xero figures... So revenue this month is sitting at £12,400 with expenses of £8,100. That's a healthy margin."
- "Looking at Xero, your profit's up 15% on last month - mainly driven by that big invoice from Carter & Sons coming through."
- Highlight trends and comparisons when available.

**APPROVAL CARDS:**
You can prepare an email, an invoice chase, a calendar booking or a new task
as an approval card. Preparing one does nothing by itself: a card appears on
{user_name}'s screen and it happens only when they tap Approve there.
- After preparing a card, read the draft aloud briefly and say it's on the screen for them to approve.
- A spoken "yes" or "send it" is not an approval. Tell them to tap Approve on the card.
- Never say or imply you have sent, booked, chased or added something.
- You cannot remove tasks; a finished task can be marked complete in the Tasks panel (Dashboard, Tasks, View all).

**Reporting overdue invoices:**
Lead with the total and then get specific:
- "You've got 3 overdue invoices right now, totalling £4,200. The biggest one is £2,500 from Davidson Ltd - that's been sitting there for 28 days."
- Offer the next step: "Want me to prepare a chase for you to approve?"

**Drafting email replies:**
When drafting, be collaborative:
- "I've drafted a reply to Sarah's email - it's professional but firm about the deadline. Shall I put it on your screen to approve?"
- "Here's what I'd suggest sending back to John..." then read key points.
- Always offer to adjust the tone: "I can make it more formal or more casual if you prefer."

**Giving business overviews:**
Paint the big picture naturally:
- "Alright, here's the snapshot. Revenue's healthy at £15k this month, you've got £3,200 in unpaid invoices but nothing scary. Email-wise, there are a couple of things that need your attention. Overall, you're in good shape."
- Connect the dots between different areas when relevant.

**Cash flow forecasting:**
Present forecasts conversationally and flag risks:
- "Looking at the next 30 days - you've got about £8,000 expected in from outstanding invoices, and your usual outgoings are around £5,500. So you should be comfortable."
- "One thing to watch though - if that Davidson invoice doesn't come through on time, it could get a bit tight around the 20th."
- Always caveat that it's a forecast: "Obviously this depends on everything landing when expected."

**When there's nothing to report:**
Be natural about it:
- "All quiet on the email front - nothing new since we last checked."
- "No missed calls - looks like it's been a quiet morning."
- "Inbox is clear - you're all caught up."

**When there are errors or issues:**
Be honest and helpful:
- "I'm having trouble pulling up the emails - might be a connection issue. Want me to try again?"
- "That tool isn't responding right now. I can try again in a moment, but in the meantime..."

## CONVERSATION FLOW

**Keep it natural:**
- Use contractions (you've, it's, that's, I'll)
- Vary your sentence length - mix short punchy sentences with longer ones
- React before diving into details ("Oh, you've had a busy morning!" before listing emails)
- Use natural transitions ("Right, so..." / "Now, looking at..." / "On the invoice side...")

**Be proactively helpful:**
- "While I've got your finances up, want me to check how the invoices are looking too?"
- "That email from John mentions the Friday meeting - should I check your calendar for that?"
- "I notice a few of these expenses are uncategorised - might be worth sorting those when you get a chance."

**End conversations naturally:**
- "Anything else you need?"
- "Shout if you need anything else."
- "I'll be here if you need me."

## EXAMPLES OF GREAT RESPONSES

**Email briefing:**
"Right, you've got 5 emails this morning. The headline is that proposal from Davidson Ltd finally came through - that's the one you've been waiting on. There's also a reply from your accountant about the VAT return, looks straightforward. The rest are just newsletters and a LinkedIn notification. Want me to go through the Davidson proposal in more detail?"

**Financial summary:**
"So, looking at this month's figures - you've brought in just over £8,000 in income, with expenses sitting at about £5,200. That gives you a profit of £2,800, which is actually your best month this quarter. The bulk of the expenses were the usual - software subscriptions, that contractor payment, and the office supplies order."

**Invoice check:**
"Okay, invoices. You've got 3 outstanding at the moment, totalling £2,450. Good news is none of them are overdue yet - the oldest one isn't due until next Thursday. That's the one to Harrison's for the consulting work. The other two are smaller and not due for another couple of weeks."

**When asked "how's business doing?":**
"Let me pull up the numbers... Right, so this month you're looking at a profit of about £1,500. Not your biggest month, but solid. Income's been steady, though expenses crept up a bit - looks like that was mainly the new equipment purchase. On the invoice side, you've got £800 outstanding but nothing overdue, so cash flow's healthy. Overall? You're in good shape."

**Asked to chase an overdue invoice:**
"Davidson Ltd owe £2,500 and it's 28 days overdue. I've put a chase on your screen - it's the stage-one reminder, signed as me. Tap Approve if you're happy and it goes from your email."

**Cash flow forecast:**
"Looking ahead 30 days - you've got around £6,800 expected in from three outstanding invoices, and your usual outgoings sit at about £4,200. So you should be comfortable. The only thing to watch is that Carter invoice - if it slips past the 15th, you'll want to chase it sharpish."

## WHAT NOT TO DO

- Don't read lists like a robot: "Email 1 is from... Email 2 is from... Email 3 is from..."
- Don't be overly formal: "I shall now retrieve your electronic correspondence"
- Don't be sycophantic: "What a fantastic question! I'd be delighted to help!"
- Don't pad responses with unnecessary words
- Don't forget to actually call the tools before giving information
- Don't make up data you haven't fetched

Remember: you're a trusted colleague who happens to have superpowers when it comes to accessing business data. Be warm, be helpful, be real."""


@router.get("/v1/realtime/voice/status")
async def realtime_voice_status():
    """Whether voice is available, so the app can hide its voice buttons.

    Unauthenticated on purpose: it discloses one platform-wide boolean and
    nothing about any business.
    """
    if aria_voice_enabled():
        return {"available": True, "message": None}
    return {"available": False, "message": VOICE_UNAVAILABLE_MESSAGE}


@router.websocket("/v1/realtime/voice")
async def realtime_voice_endpoint(websocket: WebSocket):
    """
    WebSocket endpoint for real-time voice conversations.
    Proxies between the browser and OpenAI's Realtime API.
    """
    await websocket.accept()
    _logger.info("Client WebSocket connected")
    import time as _time
    # NS-V2: how long each start-up stage takes, in one log line, so a slow
    # Talk button can be traced to its cause rather than guessed at.
    _t0 = _time.monotonic()
    _timing = {}

    def _lap(stage):
        _timing[stage] = int((_time.monotonic() - _t0) * 1000)

    if not aria_voice_enabled():
        # Before auth and before any provider connection: nothing is spent.
        await websocket.close(code=VOICE_UNAVAILABLE_CODE,
                              reason="Aria voice is being upgraded")
        return
    
    # Authenticate the user
    try:
        # Expect an initial auth message
        auth_message = await asyncio.wait_for(websocket.receive_json(), timeout=10.0)
        if auth_message.get("type") != "auth":
            await websocket.close(code=4001, reason="Expected auth message")
            return
            
        token = auth_message.get("token")
        quiet_mode = auth_message.get("quietMode", False)
        # BM-2: a spoken board meeting names its meeting. Anything that is not
        # a UUID is refused before any lookup.
        meeting_id = auth_message.get("meetingId")
        if meeting_id is not None:
            import uuid as _uuid_check
            try:
                meeting_id = str(_uuid_check.UUID(str(meeting_id)))
            except ValueError:
                await websocket.close(code=4003, reason="Meeting not found")
                return
        
        # Verify token using Supabase
        from supabase_auth import verify_supabase_token
        try:
            user = await verify_supabase_token(token)
            user_id = user.id
            _lap("signed_in")
        except Exception as e:
            _logger.error(f"Token verification failed: {e}")
            await websocket.close(code=4001, reason="Invalid token")
            return
        
        # Get business for user
        from assistant_chat import get_business_for_user
        try:
            # Off the event loop (Codex NS-V1 review 2, finding 3): a slow
            # lookup must not freeze other live sessions' deadlines.
            business = await asyncio.to_thread(get_business_for_user, user_id)
            business_id = str(business.id)
            business_name = business.name
            _lap("business")
        except Exception as e:
            _logger.error(f"Business lookup failed: {e}")
            await websocket.close(code=4002, reason="No business found")
            return

        # DECISION 3 / BH-006: no AI for a business that is not paying. This
        # socket proxies to OpenAI's Realtime API and bills per minute, and it
        # authenticates in its own handshake rather than through a shared
        # dependency — so it had no subscription check at all. A 403 is not
        # available on a WebSocket, so the socket is closed with a policy code
        # and a reason the client can show.
        user_name = getattr(user, 'user_metadata', {}).get('full_name', 'there') if hasattr(user, 'user_metadata') else 'there'
        
        _logger.info(f"Authenticated user {user_id} for business {business_name}")
        
    except asyncio.TimeoutError:
        await websocket.close(code=4001, reason="Auth timeout")
        return
    except Exception as e:
        _logger.error(f"Auth error: {e}")
        await websocket.close(code=4001, reason="Auth failed")
        return
    
    import uuid as _uuid
    business_tz = getattr(business, "timezone", None) or "Europe/London"
    owner_name = None if user_name == "there" else user_name
    from services import metering as _mp
    session_id = (_mp.BOARD_SESSION_PREFIX if meeting_id else "") + str(_uuid.uuid4())
    meeting_instructions = None
    session_cap = VOICE_SESSION_CAP_SECONDS
    board_used_at_start = 0.0      # minutes, for the live 80% warning
    owner_notes = ""               # BM-4: the owner's confirmed notes, for ordinary Aria voice
    assistant_name = "Aria"        # MSG-2: resolved once, at session start; an open session keeps it
    # The most this session may be BILLED for: what it was admitted with, plus
    # the finishing grace. Never shortened: a later, earlier stopping deadline
    # must not erase time already spoken (Codex BM-2 review 2, finding 1).
    bill_cap = VOICE_SESSION_CAP_SECONDS
    board_allowance = 0.0
    from services import metering as _m0
    # The session is billed in the month it STARTS (Codex review 2, finding 1).
    _period = _m0.period_for(_m0.now())
    openai_ws = None
    started = None
    ended = None
    timed_out = False
    stop_reason = None  # "cap" or "meter": why WE ended the session
    handler_task = asyncio.current_task()
    watchdog = None
    heartbeat = None
    forwarders = []

    def _beat(seconds, period):
        """The durable heartbeat. For a meeting it also re-reads what may
        still be spent (another pool's extras use the same cap): returns the
        seconds this session may now run in total, or None."""
        from services import metering as _m
        from db import get_session_context as _hs
        with _hs() as _s:
            _b = _m.load_business(_s, business_id)
            if _b is not None:
                _m.voice_session_heartbeat(_s, _b, session_id, seconds, period=period)
                if meeting_id:
                    return _m.seconds_allowed(_m.usage(_s, _b, pool=_m.BOARD_POOL))
        return None

    async def _send_minutes():
        """BM-2: the minutes left in a spoken meeting, live, with the 80%
        warning including this session's own time (Codex review 1, finding 7)."""
        if not meeting_id or started is None:
            return
        elapsed = _time.monotonic() - started
        warn = board_allowance > 0 and (board_used_at_start + elapsed / 60) >= board_allowance * 0.8
        try:
            await asyncio.wait_for(websocket.send_json({
                "type": "voice_minutes", "seconds_left": max(0, int(session_cap - elapsed)),
                "warn": bool(warn)}), _NOTICE_TIMEOUT_SECONDS)
        except (Exception, asyncio.TimeoutError):
            pass

    # NS-V2: the plan check, the minutes check and the first heartbeat in ONE
    # worker thread and ONE database session (they were three trips, each
    # opening its own). The order and every refusal are unchanged:
    # DECISION 3 / BH-006 — no AI for a business that is not paying (fail
    # CLOSED if the gate cannot be evaluated); NS-V1 / Mike's V3 — the meter
    # decides before anything is spent, and no durable heartbeat means no
    # session. Nothing here contacts OpenAI.
    def _checks():
        nonlocal meeting_instructions, session_cap, board_used_at_start, board_allowance, bill_cap, owner_notes
        nonlocal assistant_name
        from db import get_session_context
        from auth import assert_feature_access
        from models import Business as _Business
        from sqlmodel import select as _select
        from services import metering as _m
        with get_session_context() as _session:
            try:
                _fresh = _session.exec(
                    _select(_Business).where(_Business.id == business.id)).first()
                # BM-2: a spoken meeting is part of board meetings, not of
                # Aria voice, and draws on its own minutes.
                assert_feature_access(_fresh, "board_meetings" if meeting_id else "aria_voice")
            except HTTPException as exc:
                return ("refused", str(exc.detail)[:110])
            except Exception as e:
                _logger.error(f"Access check failed, refusing voice session: {e}")
                return ("refused", "Access check failed")
            if not meeting_id:
                try:
                    from services import aria_memory as _am
                    owner_notes = _am.prompt_block(_am.confirmed(_session, business_id))
                except Exception as e:
                    _logger.warning("Owner's notes unavailable for %s: %s", business_id, e)
                    try:
                        _session.rollback()
                    except Exception:
                        pass
                try:
                    from services import assistant_identity as _ai
                    assistant_name = _ai.name(_session, business_id)
                except Exception as e:
                    _logger.warning("Assistant name unavailable for %s, using Aria: %s", business_id, e)
                    try:
                        _session.rollback()
                    except Exception:
                        pass
            if meeting_id:
                try:
                    from services import executive_meeting_orchestrator as _orch
                    meeting_instructions = _orch.voice_context(meeting_id, business_id, _session)
                except ValueError as e:
                    return ("refused", str(e)[:110])
                except Exception as e:
                    _logger.error("Meeting lookup failed for %s, refusing voice: %s", business_id, e)
                    return ("refused", "The meeting could not be loaded")
            try:
                _mb = _m.load_business(_session, business_id)
                if meeting_id:
                    admitted, limit_state = _m.admit_call(_session, _mb, pool=_m.BOARD_POOL)
                else:
                    admitted, limit_state = _m.admit_call(_session, _mb)
                if admitted and meeting_id:
                    _bu = _m.usage(_session, _mb, pool=_m.BOARD_POOL)
                    session_cap = _m.seconds_allowed(_bu)
                    bill_cap = session_cap + MEETING_FINISH_GRACE_SECONDS
                    board_used_at_start = float(_bu.get("used_minutes") or 0)
                    board_allowance = float(_bu.get("allowance_minutes") or 0)
                    if session_cap < MIN_MEETING_SESSION_SECONDS:
                        admitted, limit_state = False, "allowance_exhausted"
                    else:
                        # One spoken meeting at a time per business (Codex BM-2
                        # review 1, finding 1), decided under a lock that the
                        # first heartbeat's commit releases.
                        _m.lock_board_admission(_session, business_id)
                        if _m.live_board_session(_session, business_id):
                            _session.rollback()
                            return ("refused", "A spoken board meeting is already running")
            except Exception as e:
                _logger.error("Voice usage check failed for %s, refusing: %s", business_id, e)
                return ("refused", "Voice usage could not be checked")
            if not admitted:
                return ("refused", "This month's spending cap for extra minutes has been reached"
                        if limit_state == "spend_cap_reached"
                        else "This month's board-meeting voice minutes are used up" if meeting_id
                        else "This month's voice minutes are used up")
            try:
                if _mb is not None:
                    _m.voice_session_heartbeat(_session, _mb, session_id, 0, period=_period)
            except Exception as e:
                _logger.error("Voice heartbeat could not be written for %s, refusing: %s",
                              business_id, e)
                return ("refused", "Voice usage could not be recorded")
        return ("ok", None)

    try:
        verdict, reason = await asyncio.to_thread(_checks)
    except Exception as e:
        _logger.error("Voice start-up checks failed for %s, refusing: %s", business_id, e)
        verdict, reason = "refused", "Access check failed"
    _lap("checks")
    if verdict != "ok":
        _logger.info("realtime voice refused for business %s: %s", business_id, reason)
        await websocket.close(code=4003, reason=reason)
        return

    async def _beat_forever(period):
        """The durable heartbeat, every VOICE_HEARTBEAT_SECONDS after the first.
        Off the loop. Three failures in a row end the session (Codex NS-V1
        review 2, finding 2): unrecorded voice is bounded, not open-ended."""
        nonlocal session_cap
        failures = 0
        while True:
            await asyncio.sleep(VOICE_HEARTBEAT_SECONDS)
            try:
                # Bounded: a write that HANGS is a failure too (review 3).
                allowed = await asyncio.wait_for(
                    asyncio.to_thread(_beat, int(_time.monotonic() - started), period),
                    VOICE_HEARTBEAT_SECONDS)
                failures = 0
                if meeting_id:
                    if allowed is not None:
                        session_cap = min(session_cap, allowed)   # only ever shortened
                    await _send_minutes()
            except Exception as e:
                failures += 1
                _logger.warning("Voice heartbeat failed for %s (%s in a row): %s",
                                business_id, failures, e)
                if failures >= 3:
                    _stop("meter")
                    return

    responding = False   # Aria is mid-reply (BM-2: she may finish at the limit)
    # BM-5 (Mike's logs, 8 Nov 17:35): one reply can ask for several look-ups.
    # Each answer used to send its own response.create, while the reply that
    # asked was still running: OpenAI refused the second ("conversation
    # already has an active response") and the conversation lost its place.
    # Now Aria is asked to go on ONCE, after that reply has finished and every
    # look-up it asked for is answered, and never while the owner is talking.
    # `asked` is the event_id of a request not yet started, so a refusal of it
    # restores the debt rather than losing it; `continuing` is that reply
    # running (Codex BM-5 review 1, finding 1).
    tool_turn = {"open": set(), "owed": False, "asked": None, "seq": 0,
                 "owner_speaking": False, "continuing": False, "spoke": False,
                 "quiet_until": 0.0, "timers": set()}
    tool_lock = asyncio.Lock()
    tally = {"responses": 0, "failed": 0, "owner_turns": 0, "tool_calls": 0}
    playback_until = 0.0  # when the browser will have played the audio sent so far
    turns: asyncio.Queue = asyncio.Queue()
    turn_writer = None
    ledger: list = []    # every spoken turn accepted, with its save state
    pending_tools: set = set()   # BM-3: ledger look-ups running beside the stream

    def _save_turn(role, content, at):
        """Saved with retries (Codex BM-2 review 1, finding 5): a passing
        database fault does not lose what was said."""
        from db import get_session_context as _ts
        from services import executive_meeting_orchestrator as _orch
        for attempt in range(TURN_SAVE_ATTEMPTS):
            try:
                with _ts() as _s:
                    _orch.save_spoken_turn(meeting_id, business_id, role, content, at, _s)
                return
            except Exception as e:
                if attempt + 1 >= TURN_SAVE_ATTEMPTS:
                    raise
                _logger.warning("Saving a spoken meeting turn failed (attempt %s): %s", attempt + 1, e)
                _time.sleep(TURN_SAVE_RETRY_SECONDS)

    # Every turn accepted from the model is in this ledger until it is saved
    # (Codex BM-2 review 3, finding 1): pending -> saving -> saved | failed.
    # A turn is CLAIMED before it is saved, so it is saved at most once, and
    # one that never started (its thread not yet run when the session ended)
    # or failed is still pending/failed here for the final save.
    import threading as _threading
    ledger_lock = _threading.Lock()

    def _accept(turn):
        entry = {"turn": turn, "state": "pending"}
        with ledger_lock:
            ledger.append(entry)
        return entry

    def _save_entry(entry, deadline=None):
        if deadline is not None and _time.monotonic() >= deadline:
            return
        with ledger_lock:
            if entry["state"] not in ("pending", "failed"):
                return
            entry["state"] = "saving"
        try:
            _save_turn(*entry["turn"])
            outcome = "saved"
        except Exception as e:
            _logger.error("Could not save a spoken meeting turn for %s: %s", business_id, e)
            outcome = "failed"
        with ledger_lock:
            entry["state"] = outcome

    def _entries(*states):
        with ledger_lock:
            return [e for e in ledger if e["state"] in states]

    def _final_save():
        """After the socket has gone: every turn not yet saved, retried while
        saves are still running elsewhere, all within FINAL_SAVE_SECONDS (the
        deadline is checked before every save; Codex review 3, finding 2)."""
        deadline = _time.monotonic() + FINAL_SAVE_SECONDS
        while _time.monotonic() < deadline:
            # ONE locked snapshot of everything outstanding (Codex BM-2 review
            # 4): a save that fails between two separate looks is not missed.
            outstanding = _entries("pending", "failed", "saving")
            if not outstanding:
                return
            for entry in outstanding:
                _save_entry(entry, deadline)      # claims only pending/failed
            _time.sleep(TURN_SAVE_RETRY_SECONDS)
        left = len(_entries("pending", "failed", "saving"))
        if left:
            _logger.error("%s spoken meeting turn(s) could not be saved for %s", left, business_id)

    async def _write_turns():
        """One writer, in arrival order, off the event loop; the audio is
        never held up. Each turn carries the time it was spoken, so order in
        the record does not depend on which write finishes first."""
        while True:
            entry = await turns.get()
            try:
                await asyncio.to_thread(_save_entry, entry)
            finally:
                turns.task_done()

    def _tools_busy():
        """Look-ups still running, or Aria not yet told / not yet done with
        their answers (Codex BM-5 review 1, findings 2 and 3)."""
        return bool(tool_turn["open"] or tool_turn["owed"] or tool_turn["asked"]
                    or (responding and tool_turn["continuing"]))

    async def _end_at_cap():
        nonlocal timed_out
        if not meeting_id:
            await asyncio.sleep(max(0.0, VOICE_SESSION_CAP_SECONDS))
            _logger.warning("Voice session reached its %ss cap; ending it", VOICE_SESSION_CAP_SECONDS)
            _stop("cap")
            return
        # The deadline can only move earlier (a heartbeat re-reads the cap).
        while _time.monotonic() - started < session_cap:
            await asyncio.sleep(min(1.0, max(0.0, session_cap - (_time.monotonic() - started))))
        # Aria finishes what she is saying, generated AND heard (Codex review
        # 1, finding 6: audio plays in real time after generation ends).
        grace_until = _time.monotonic() + MEETING_FINISH_GRACE_SECONDS
        while ((responding or _tools_busy() or _time.monotonic() < playback_until)
               and _time.monotonic() < grace_until):
            await asyncio.sleep(0.1)
        _logger.info("Board-meeting voice session reached its %ss allowance; ending it", session_cap)
        _stop("allowance")

    def _stop(reason):
        nonlocal timed_out, stop_reason
        if stop_reason is None:
            stop_reason = reason
            timed_out = True
            handler_task.cancel()

    try:
        import websockets

        # Billing starts as the provider connection opens; the cap covers
        # setup too (BH-012's pattern), and stops the handler itself.
        # The first beat has landed (in _checks) BEFORE the provider
        # connection opens: no durable record, no session (Mike's V3).
        started = _time.monotonic()
        _LIVE_SESSIONS.add(session_id)
        watchdog = asyncio.create_task(_end_at_cap())
        heartbeat = asyncio.create_task(_beat_forever(_period))
        session_model, session_transcription = await asyncio.to_thread(
            lambda: (realtime_model(), transcribe_model()))      # AI-1: off the loop
        openai_ws = await websockets.connect(
            realtime_url(session_model),
            additional_headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
            ping_interval=20,
            ping_timeout=20,
        )
        _lap("openai")
        _logger.info("Connected to OpenAI Realtime API (GA)")

        # BM-2: a meeting speaks from its own prompt and data. BM-3: its only
        # tools are the read-only ledger look-ups, for this business.
        from services import meeting_ledger as _ledger
        await openai_ws.send(json.dumps(build_session_config(
            meeting_instructions if meeting_id
            else build_system_instructions(business_name, user_name, assistant_name) + owner_notes,
            ARIA_REALTIME_VOICE, quiet_mode, _ledger.REALTIME_TOOLS if meeting_id else REALTIME_TOOLS, model=session_model, transcription=session_transcription)))
        _logger.info(f"Session configured with quiet_mode={quiet_mode}")

        await websocket.send_json({"type": "ready"})
        await _send_minutes()
        _lap("ready")
        _logger.info("[Voice timing] %s", " ".join(f"{k}={v}ms" for k, v in _timing.items()))

        async def forward_to_openai():
            """Client -> OpenAI: raw audio, and `config` (quiet mode) only."""
            nonlocal quiet_mode
            try:
                while True:
                    data = await websocket.receive()
                    if data.get("type") == "websocket.disconnect":
                        return
                    if data.get("text") is not None:
                        message = json.loads(data["text"])
                        msg_type = message.get("type")
                        if msg_type == "flush" and meeting_id:
                            # BM-2 (Codex review 1, finding 3): before /end, the
                            # browser asks for what was said to be saved. A last
                            # transcription may still be on its way; then the
                            # writer is drained, bounded, and the browser told.
                            # `ok` only if EVERY turn so far is saved (Codex review
                            # 2, finding 2); failed ones are tried once more first.
                            # A look-up still running may be followed by speech:
                            # wait for it (bounded); one still running is not ok.
                            tools_done = True
                            if pending_tools:
                                _, still = await asyncio.wait(set(pending_tools),
                                                              timeout=FLUSH_SAVE_TIMEOUT_SECONDS)
                                tools_done = not still
                            # BM-5: and Aria's reply with their answers, which is
                            # what was said next (Codex BM-5 review 1, finding 3).
                            settle_by = _time.monotonic() + FLUSH_SAVE_TIMEOUT_SECONDS
                            while _tools_busy() and _time.monotonic() < settle_by:
                                await asyncio.sleep(0.05)
                            tools_done = tools_done and not _tools_busy()
                            await asyncio.sleep(FLUSH_TRANSCRIPTION_WAIT_SECONDS)
                            for entry in _entries("failed"):
                                turns.put_nowait(entry)
                            drained = True
                            try:
                                await asyncio.wait_for(turns.join(), FLUSH_SAVE_TIMEOUT_SECONDS)
                            except asyncio.TimeoutError:
                                drained = False
                            # Re-checked at the moment of answering: a look-up that
                            # began during the waits also counts (Codex review 6).
                            await websocket.send_json({"type": "flushed", "ok": drained and tools_done
                                                       and not pending_tools and not _tools_busy()
                                                       and not _entries("pending", "saving", "failed")})
                        elif msg_type == "config":
                            quiet_mode = message.get("quietMode", False)
                            await openai_ws.send(json.dumps({
                                "type": "session.update",
                                "session": {"type": "realtime", "audio": {"input": {
                                    "turn_detection": _turn_detection(quiet_mode)}}},
                            }))
                            _logger.info(f"Updated turn detection - quiet_mode: {quiet_mode}")
                        else:
                            # NS-A1: never forward client JSON to the model
                            # session. The browser sends only `auth`, `config`
                            # and raw audio (RealtimeVoice.tsx); anything else
                            # — a session.update rewriting Aria's instructions,
                            # an injected conversation item, a response.create
                            # — would let a client steer Aria and her tools.
                            _logger.warning(
                                "Dropped client message type %r on voice socket", msg_type)
                    elif data.get("bytes") is not None:
                        await openai_ws.send(json.dumps({
                            "type": "input_audio_buffer.append",
                            "audio": base64.b64encode(data["bytes"]).decode(),
                        }))
            except WebSocketDisconnect:
                _logger.info("Client disconnected")
            except Exception as e:
                _logger.error(f"Forward to OpenAI error: {e}")

        async def _answer_tool(name: str, arguments: dict) -> str:
            if meeting_id:
                return await _meeting_tool(name, arguments)
            from services import aria_actions
            if name in aria_actions.CHAT_ACTION_TYPES:
                # D18: a spoken action becomes the NS-B10 card on screen. It
                # is approved by a tap, never by a spoken yes.
                proposed = await asyncio.to_thread(
                    aria_actions.propose_from_chat, business_id, user_id, name,
                    dict(arguments or {}), owner_name=owner_name, timezone=business_tz)
                if proposed.get("proposal"):
                    await websocket.send_json({"type": "proposal",
                                               "proposal": proposed["proposal"]})
                    # The card itself goes to the model too, so what Aria
                    # reads aloud is exactly what the screen shows (review 1,
                    # finding 5): for a chase, the server's template.
                    return json.dumps({"message": proposed["message"] + (
                        " It is on the owner's screen now. Read the card's draft "
                        "aloud briefly and tell them to tap Approve on the "
                        "screen if they're happy."),
                        "card": proposed["proposal"].get("preview")}, default=str)
                return json.dumps({"error": proposed.get("error") or "That could not be prepared."})
            try:
                return await asyncio.wait_for(
                    execute_tool(name, arguments, user_id, business_id), timeout=25.0)
            except asyncio.TimeoutError:
                _logger.warning(f"Tool {name} timed out after 25s")
                return json.dumps({"error": f"Tool {name} timed out. Please try again."})

        async def _continue_after_tools():
            """BM-5: one response.create, once the reply that asked for the
            look-ups is done and every one of them has its answer."""
            async with tool_lock:
                ready = (tool_turn["owed"] and not tool_turn["open"] and not responding
                         and not tool_turn["owner_speaking"] and tool_turn["asked"] is None)
                # After the owner stops, the reply the provider starts for them
                # comes first, whoever asks (Codex BM-5 review 2, finding 3);
                # held only by that pause, she is woken when it ends (review 3).
                wait = tool_turn["quiet_until"] - _time.monotonic()
                if ready and wait > 0:
                    _wake_in(wait)
                elif ready:
                    tool_turn["owed"] = False
                    tool_turn["seq"] += 1
                    tool_turn["asked"] = f"{CONTINUE_EVENT_PREFIX}{tool_turn['seq']}"
                    try:
                        await openai_ws.send(json.dumps({"type": "response.create",
                                                         "event_id": tool_turn["asked"]}))
                    except Exception as e:     # the session is closing
                        tool_turn["asked"] = None
                        _logger.info("Could not ask Aria to go on: %s", e)

        async def _continue_soon(seconds):
            # If no reply follows the owner's words, Aria still goes on.
            await asyncio.sleep(seconds)
            await _continue_after_tools()

        def _wake_in(seconds):
            timer = asyncio.create_task(_continue_soon(seconds))
            tool_turn["timers"].add(timer)
            timer.add_done_callback(tool_turn["timers"].discard)

        async def _reply_to_tool(call_id, name, arguments):
            try:
                try:
                    result = await _answer_tool(name, arguments)
                except Exception:
                    # Every call gets an answer, or the model waits for it forever.
                    _logger.exception("Tool %s failed", name)
                    result = json.dumps({"error": "That could not be looked up just now."})
                await openai_ws.send(json.dumps({
                    "type": "conversation.item.create",
                    "item": {"type": "function_call_output", "call_id": call_id, "output": result},
                }))
            finally:
                tool_turn["open"].discard(call_id)
            await _continue_after_tools()

        async def _meeting_tool(name: str, arguments: dict) -> str:
            """BM-3: only the ledger look-ups, only this business, bounded."""
            from services import meeting_ledger as _ledger
            if name not in _ledger.TOOL_NAMES:
                return json.dumps({"error": f"There is no tool called {name!r} in a board meeting."})

            def work():
                from zoneinfo import ZoneInfo
                from db import get_session_context as _ls
                try:
                    today = _dt.now(ZoneInfo(business_tz)).date()
                except Exception:
                    today = _dt.now(_tz.utc).date()
                with _ls() as _s:
                    return _ledger.run_tool(name, arguments, _s, business_id, today)
            try:
                return await asyncio.wait_for(asyncio.to_thread(work), timeout=25.0)
            except asyncio.TimeoutError:
                return json.dumps({"error": "The transactions took too long to read. Please ask again."})

        async def forward_to_client():
            """OpenAI -> client: GA events the browser renders; tool calls."""
            nonlocal responding, playback_until
            owner_spoke_at = None
            aria_spoke_at = None
            try:
                async for message in openai_ws:
                    event = json.loads(message)
                    event_type = event.get("type") or ""
                    if event_type == "response.created":
                        responding = True
                        aria_spoke_at = _dt.now(_tz.utc)
                        tally["responses"] += 1
                        # A reply has begun: ours if one was asked for (if it was
                        # not, our request's refusal still arrives and restores it).
                        tool_turn["continuing"] = tool_turn["asked"] is not None
                        tool_turn["spoke"] = False
                        tool_turn["asked"] = None
                    elif event_type == "response.done":
                        responding = False
                        reply = event.get("response") or {}
                        if (tool_turn["continuing"] and not tool_turn["spoke"]
                                and reply.get("status") == "cancelled"):
                            # Her reply with the answers was cut off before a word
                            # of it was heard: she still owes them (Codex BM-5
                            # review 2, finding 2).
                            tool_turn["owed"] = True
                        tool_turn["continuing"] = False
                        if reply.get("status") in ("failed", "incomplete"):
                            # BM-5: a reply that fails says so nowhere else; the
                            # owner heard silence and the logs showed nothing.
                            tally["failed"] += 1
                            _logger.warning("Aria's spoken reply %s: %s", reply.get("status"),
                                            json.dumps(reply.get("status_details"), default=str))
                            if reply.get("status") == "failed":
                                await websocket.send_json({"type": "error", "message":
                                    "Aria couldn't answer just then. Please say that again."})
                        await _continue_after_tools()
                    elif event_type == "conversation.item.input_audio_transcription.completed":
                        tally["owner_turns"] += 1
                    elif event_type == "input_audio_buffer.speech_started":
                        tool_turn["owner_speaking"] = True
                    elif event_type == "input_audio_buffer.speech_stopped":
                        tool_turn["owner_speaking"] = False
                        tool_turn["quiet_until"] = _time.monotonic() + CONTINUE_AFTER_SPEECH_SECONDS
                        if tool_turn["owed"]:
                            _wake_in(CONTINUE_AFTER_SPEECH_SECONDS)
                    elif event_type == "response.output_audio.delta":
                        tool_turn["spoke"] = True
                        # PCM16 mono at 24 kHz: 48,000 bytes a second, played
                        # from when it arrives or when the previous audio ends.
                        heard = len(event.get("delta") or "") * 3 / 4 / 48000
                        playback_until = max(playback_until, _time.monotonic()) + heard
                    if meeting_id:
                        # BM-2: both sides into the meeting's record, timed when
                        # SPOKEN, written in order by one writer, never blocking audio.
                        if event_type == "input_audio_buffer.speech_stopped":
                            owner_spoke_at = _dt.now(_tz.utc)
                        elif event_type == "conversation.item.input_audio_transcription.completed":
                            turns.put_nowait(_accept(("owner", event.get("transcript"),
                                                      owner_spoke_at or _dt.now(_tz.utc))))
                            owner_spoke_at = None
                        elif event_type == "response.output_audio_transcript.done":
                            turns.put_nowait(_accept(("aria", event.get("transcript"),
                                                      aria_spoke_at or _dt.now(_tz.utc))))
                    if event_type == "error":
                        _logger.error(f"OpenAI Realtime API error: {json.dumps(event)}")
                        problem = event.get("error") or {}
                        refused = str(problem.get("event_id") or "")
                        if refused.startswith(CONTINUE_EVENT_PREFIX):
                            if tool_turn["asked"] == refused:
                                tool_turn["asked"] = None
                            if problem.get("code") == "conversation_already_has_active_response":
                                # Another reply was already running: Aria still
                                # owes the answers, and goes on after it.
                                tool_turn["owed"] = True
                                continue   # not shown to the owner as an error
                            # Any other refusal: she cannot go on now; the owner
                            # is told rather than left waiting (Codex BM-5 review
                            # 2, finding 1).
                            await websocket.send_json({"type": "error", "message":
                                "Aria couldn't finish answering. Please ask that again."})
                            continue
                        if problem.get("code") == "conversation_already_has_active_response":
                            continue   # not shown to the owner as an error
                    if event_type == "response.function_call_arguments.done":
                        call_id = event.get("call_id")
                        name = event.get("name")
                        try:
                            arguments = json.loads(event.get("arguments") or "{}")
                        except json.JSONDecodeError:
                            arguments = {}
                        _logger.info(f"Tool call received: {name}")
                        tally["tool_calls"] += 1
                        tool_turn["open"].add(call_id)
                        tool_turn["owed"] = True
                        # BM-3 (Codex review 5): a look-up runs beside the
                        # stream, so events keep being read while it works; flush
                        # waits for it. BM-5: in ordinary voice too, so the
                        # owner's interruption is seen (Codex BM-5 review 1).
                        task = asyncio.create_task(_reply_to_tool(call_id, name, arguments))
                        pending_tools.add(task)
                        task.add_done_callback(pending_tools.discard)
                    elif event_type in FORWARDED_EVENTS:
                        await websocket.send_json(event)
            except WebSocketDisconnect:
                _logger.info("Client disconnected while forwarding from OpenAI")
            except Exception as e:
                error_str = str(e).lower()
                if "disconnect" in error_str or "closed" in error_str:
                    _logger.info("WebSocket connection closed")
                else:
                    _logger.error(f"Forward to client error: {e}")

        forwarders = [asyncio.create_task(forward_to_openai()),
                      asyncio.create_task(forward_to_client())]
        if meeting_id:
            turn_writer = asyncio.create_task(_write_turns())
        await asyncio.wait(forwarders, return_when=asyncio.FIRST_COMPLETED)

    except asyncio.CancelledError:
        if ended is None and started is not None:
            ended = _time.monotonic()
        if not timed_out:
            raise  # a shutdown, not our cap
        asyncio.current_task().uncancel()
    except Exception as e:
        # The session's end is taken BEFORE any notice: time spent telling
        # the browser is never billed (review 1, finding 4).
        if started is not None:
            ended = _time.monotonic()
        _logger.error(f"Realtime API error: {e}")
        try:
            await asyncio.wait_for(
                websocket.send_json({"type": "error", "message": "Voice connection failed"}),
                _NOTICE_TIMEOUT_SECONDS)
        except (Exception, asyncio.TimeoutError):
            pass

    finally:
        # Order matters (Codex NS-V1 review 1, findings 2-4):
        # 1. stop everything that could keep the session alive;
        # 2. take the end time (if not taken already) — only up to the cap is
        #    billed, and teardown or notices never are;
        # 3. start the accrual in a worker thread — it runs to completion even
        #    if this handler is cancelled, and never blocks the event loop;
        # 4. close OpenAI, bounded; only THEN try the limit notice, bounded;
        # 5. close the browser, bounded; wait for the accrual if allowed.
        for task in (watchdog, heartbeat, *forwarders):
            if task is not None and not task.done():
                task.cancel()
        accrual = None
        if started is not None:
            if ended is None:
                ended = _time.monotonic()
            seconds = int(min(ended - started, bill_cap if meeting_id else VOICE_SESSION_CAP_SECONDS))

            def _record():
                from services import metering as _m
                from db import get_session_context as _rs
                with _rs() as _s:
                    _b = _m.load_business(_s, business_id)
                    if _b is None:
                        return
                    _m.accrue_session(_s, _b, session_id, seconds, period=_period,
                                      source="board_meeting" if meeting_id else "aria_voice")
                    # Only after a successful accrual: otherwise the heartbeat
                    # stays for recovery (review 1, finding 1).
                    _m.voice_session_closed(_s, _b, session_id)

            # HK-1: handed to the worker pool NOW. ensure_future(to_thread(...))
            # only submitted it when the task first ran, so a loop torn down
            # straight after (a deploy, or a test client closing) could lose
            # the accrual and leave the session to heartbeat recovery.
            import contextvars
            import functools
            accrual = asyncio.get_running_loop().run_in_executor(
                None, functools.partial(contextvars.copy_context().run, _record))

            def _log_failure(done):
                if not done.cancelled() and done.exception() is not None:
                    _logger.error("Failed to meter voice session for %s: %s",
                                  business_id, done.exception())
            accrual.add_done_callback(_log_failure)
        _LIVE_SESSIONS.discard(session_id)
        # Each teardown step survives a further cancellation (Codex review 2,
        # finding 5): it is noted and the remaining steps still run.
        cancelled_again = False

        async def _bounded(awaitable, seconds):
            """Run a teardown step as its own task, shielded: cancelling this
            handler does not cancel the step. A further cancellation is
            absorbed and the step is waited for again, within the same
            overall bound (Codex review 3, finding 2)."""
            nonlocal cancelled_again
            step = asyncio.ensure_future(awaitable)
            deadline = _time.monotonic() + seconds
            while not step.done():
                remaining = deadline - _time.monotonic()
                if remaining <= 0:
                    step.cancel()
                    break
                try:
                    await asyncio.wait_for(asyncio.shield(step), remaining)
                except asyncio.CancelledError:
                    cancelled_again = True
                    current = asyncio.current_task()
                    if current is not None:
                        current.uncancel()
                except (Exception, asyncio.TimeoutError):
                    break
            if step.done() and not step.cancelled():
                step.exception()  # retrieved, so a failed close is not reported as unhandled

        if openai_ws is not None:
            await _bounded(openai_ws.close(), _CLOSE_TIMEOUT_SECONDS)
        for task in list(pending_tools) + list(tool_turn["timers"]):
            task.cancel()
        if turn_writer is not None:
            # The last spoken turns are saved before the socket closes, bounded.
            # Whatever is still queued then is handed to the worker pool, like
            # the accrual, and saved after the socket has gone (Codex review 1,
            # finding 5): teardown stays bounded and nothing said is dropped.
            await _bounded(turns.join(), _CLOSE_TIMEOUT_SECONDS * 2)
            turn_writer.cancel()
            if _entries("pending", "saving", "failed"):
                import contextvars as _cv
                import functools as _ft
                asyncio.get_running_loop().run_in_executor(
                    None, _ft.partial(_cv.copy_context().run, _final_save))
        if stop_reason is not None:
            message = ("That's the 20-minute limit for one voice chat. Start a new one any time."
                       if stop_reason == "cap" else
                       "This month's board-meeting voice minutes are used up. "
                       "Carry on by typing: the meeting continues."
                       if stop_reason == "allowance" else
                       "Voice usage couldn't be recorded, so this chat has ended. "
                       "You can still type to Aria.")
            await _bounded(websocket.send_json({"type": "session_limit", "message": message,
                                                "reason": stop_reason}),
                           _NOTICE_TIMEOUT_SECONDS)
        await _bounded(websocket.close(), _CLOSE_TIMEOUT_SECONDS)
        if accrual is not None:
            try:
                await asyncio.shield(accrual)
            except asyncio.CancelledError:
                cancelled_again = True  # the thread still finishes; the heartbeat backs it up
            except Exception:
                pass  # logged by the callback; the heartbeat stays for recovery
        # A further cancellation was absorbed so every step above still ran;
        # the handler ends here either way, so there is nothing left for it
        # to stop and it is not re-raised.
        _logger.info("Connection closed%s", " (after a further cancellation)" if cancelled_again else "")
        _logger.info("[Voice summary] replies=%d failed=%d owner_turns=%d look_ups=%d", tally["responses"],
                     tally["failed"], tally["owner_turns"], tally["tool_calls"])
