"""Choose a PrecisionSelect option in the trigger's own popup."""

import json

from playwright.sync_api import Locator, expect


def choose_option(trigger_locator: Locator, value=None, *, label=None):
    if (value is None) == (label is None):
        raise ValueError("Specify exactly one option value or label")
    page = trigger_locator.page
    trigger = trigger_locator.and_(page.locator('button[aria-haspopup="listbox"]'))
    trigger.click()
    expect(trigger).to_have_attribute("aria-expanded", "true")
    target = json.dumps(trigger.get_attribute("aria-controls"))
    menu = page.locator(f'[role="listbox"][id={target}]')
    expect(menu).to_be_visible()
    search = page.locator(f'input[role="combobox"][aria-controls={target}]')
    if search.is_visible():
        search.fill(label if label is not None else str(value))
    if label is not None:
        option = menu.get_by_role("option", name=label, exact=True)
    else:
        key = json.dumps(str(value), ensure_ascii=False)
        option = menu.locator(f'[role="option"][data-value={key}]')
    option.click()
    expect(menu).to_be_hidden()
