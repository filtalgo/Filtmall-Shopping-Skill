"""Shared presentation primitives for product, cart and shipping address cards."""
import html
import re

import card_kit

_FREE_TEXT_ID_RE = re.compile(r'(?<![A-Za-z0-9])(?:[OA]\d{10,}|[A-Za-z]{1,4}\d{9,}|\d{14,})(?![A-Za-z0-9])')


def mask_identifier(value):
    """Mask private business identifiers (orders, after-sales, tracking nos) for display."""
    text = str(value or '').strip()
    if not text:
        return ''
    if '*' in text:
        return text
    if len(text) >= 10:
        return text[:4] + '****' + text[-4:]
    if len(text) >= 6:
        return text[:2] + '****' + text[-2:]
    return text


def mask_text_identifiers(value):
    """Mask embedded long order/after-sale/tracking identifiers in free text logs."""
    if not isinstance(value, str) or not value:
        return ''
    return _FREE_TEXT_ID_RE.sub(lambda m: mask_identifier(m.group(0)), value)


def html_page(fragment, title):
    """Render a zero-JS static HTML page (non-WorkBuddy hosts & static fallbacks)."""
    return ('<!doctype html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="color-scheme" content="light dark"><title>%s</title>'
            '<style>%sbody{margin:0;background:var(--bg)}'
            '.commerce-page{max-width:800px;margin:0 auto;padding:28px 20px 48px;min-width:0}'
            '@media(max-width:480px){.commerce-page{padding:14px 12px 32px}}'
            '</style></head><body><main class="commerce-page">%s</main></body></html>\n'
            % (html.escape(title), card_kit.tokens('body'), fragment))
