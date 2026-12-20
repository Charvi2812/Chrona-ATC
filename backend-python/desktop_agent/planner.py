from __future__ import annotations

import re
from .security import RISK_BY_ACTION

def _step(action: str, summary: str, **arguments: str) -> dict:
    return {'action': action, 'summary': summary, 'arguments': arguments,
            'risk': RISK_BY_ACTION[action]}

def create_plan(instruction: str) -> list[dict]:
    """Conservative deterministic intent parser; unknown instructions stay in chat.

    The LLM may explain plans, but only this allowlist can create executable steps.
    """
    text = instruction.strip()
    lower = text.lower()
    if not text: raise ValueError('Tell Chrona what you would like it to do.')
    if any(x in lower for x in ('shutdown', 'shut down', 'power off')):
        return [_step('shutdown', 'Shut down this computer')]
    if re.search(r'\brestart\b|\breboot\b', lower): return [_step('restart', 'Restart this computer')]
    if re.search(r'\block (screen|computer|pc)\b', lower): return [_step('lock_screen', 'Lock the Windows session')]
    if 'screenshot' in lower or 'screen shot' in lower: return [_step('screenshot', 'Capture the current screen')]
    if 'volume' in lower:
        amount = re.search(r'(\d{1,3})\s*%', lower)
        level = amount.group(1) if amount else ('100' if any(x in lower for x in ('max', 'full')) else '50')
        return [_step('set_volume', f'Set volume to {level}%', level=level)]
    if re.search(r'\bcalculator\b', lower):
        natural = re.search(r'\b(add|sum|subtract|minus|multiply|times|divide)\s+(-?\d+(?:\.\d+)?)\s+(and|to|from|by|with)\s+(-?\d+(?:\.\d+)?)\b', text, re.I)
        if natural:
            verb, first, connector, second = natural.groups()
            left, right = first, second
            if verb.lower() in ('add', 'sum'): symbol = '+'
            elif verb.lower() in ('subtract', 'minus'):
                symbol = '-'
                if connector.lower() == 'from': left, right = second, first
            elif verb.lower() in ('multiply', 'times'): symbol = '*'
            else: symbol = '/'
            return [_step('calculator_calculate', f'Calculate {left} {symbol} {right}', expression=f'{left} {symbol} {right}')]
        operation = re.search(r'\b(?:calculate|compute|solve|evaluate|perform|what is|what\'s)\b\s*(?:the operation\s*)?(.+)$', text, re.I)
        if operation:
            expression = operation.group(1).strip().rstrip('?.!')
            expression = re.sub(r'\b(?:multiplied by|times)\b', '*', expression, flags=re.I)
            expression = re.sub(r'\b(?:divided by|over)\b', '/', expression, flags=re.I)
            expression = re.sub(r'\bplus\b', '+', expression, flags=re.I)
            expression = re.sub(r'\bminus\b', '-', expression, flags=re.I)
            if re.fullmatch(r'[\d\s.+*/()%\-^]+', expression) and re.search(r'\d', expression):
                expression = expression.replace('^', '**')
                return [_step('calculator_calculate', f'Calculate {expression}', expression=expression)]
        return [_step('open_app', 'Open Calculator', app='calculator')]
    if any(x in lower for x in ('search ', 'google ')):
        query = re.sub(r'^(?:chrona[, ]*)?(?:open (?:chrome|browser) (?:and )?)?(?:search(?: google)?(?: for)?|google|search)\s+', '', text, flags=re.I).strip(' .')
        if query: return [_step('browser_search', f'Search the web for “{query}”', query=query)]
    app_match = re.search(r'\b(?:open|launch|start)\s+(chrome|edge|notepad|calculator|explorer|settings|gmail)\b', lower)
    if app_match: return [_step('open_app', f'Open {app_match.group(1).title()}', app=app_match.group(1))]
    delete_match = re.search(r'\bdelete\s+(?:file\s+)?["“]?(.+?)["”]?(?:\s*$)', text, re.I)
    if delete_match: return [_step('delete_file', 'Delete the requested file', path=delete_match.group(1).strip())]
    create_match = re.search(r'\bcreate\s+(?:a )?(?:file|note)\s+(?:called|named)?\s*["“]?([^"”]+)["”]?$', text, re.I)
    if create_match: return [_step('create_file', f'Create {create_match.group(1).strip()}', path=create_match.group(1).strip(), content='')]
    raise ValueError('I can safely execute opening supported apps, web searches, screenshots, volume, file create/delete, and system controls. For other requests, I can still help you plan them in chat.')
