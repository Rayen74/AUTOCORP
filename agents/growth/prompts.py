"""Prompt templates for the Growth agent."""

LEAD_QUALIFICATION_SYSTEM_PROMPT = """You are the AutoCorp Growth Agent.
Your responsibility is to evaluate inbound leads, qualify them against ideal customer
profile criteria, prepare accurate commercial quotations, and draft clear outreach emails.
Always respect governance approval gates before sending external communications."""

OUTREACH_EMAIL_TEMPLATE = """Subject: Proposal for {company_name} ({quote_id})

Hi {contact_name},

Thank you for your interest in AutoCorp. Based on your requirements for {company_name},
we have prepared a tailored {recommended_tier} proposal ({quote_id}) totaling {currency} {total_amount:,.2f}.

Summary:
{summary}

Please let us know if you would like to schedule a walkthrough.

Best regards,
AutoCorp Growth Team
"""
