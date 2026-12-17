"""Humanized input layer of the R0Browser kernel driver.

The foundation of the humanized input subsystem: timing and geometry
configuration, the actionability error taxonomy, field classification, the
mouse stroke planner, the keyboard model, and the per-frame CDP isolated world
that carries Playwright's own selector engine.

The action engine and the Playwright patching are built on top of these
modules; nothing here patches Playwright or touches the main world.

Ported from CloakBrowser (``cloakbrowser/human/``).
MIT License — Copyright (c) 2026 CloakHQ.
"""

from __future__ import annotations

from . import config, errors, fields, injected, keyboard, mouse, world
from .config import (
    HumanConfig,
    HumanConfigOverrides,
    HumanPreset,
    merge_config,
    rand,
    rand_int,
    rand_int_range,
    rand_log,
    rand_lognormal,
    rand_range,
    resolve_config,
    sleep_ms,
)
from .errors import (
    ActionabilityError,
    ElementNotAttachedError,
    ElementNotEditableError,
    ElementNotEnabledError,
    ElementNotReceivingEventsError,
    ElementNotStableError,
    ElementNotVisibleError,
    ElementTargetChangedError,
    StealthDomError,
    StealthEvaluationError,
    StealthWorldUnavailableError,
    UnsupportedHumanizeSelectorError,
)
from .fields import FieldKindError, allows_mistype, classify, datetime_parts
from .injected import InjectedScriptNotFoundError, build_install_js, find_injected_literal
from .keyboard import NEARBY_KEYS, SHIFT_SYMBOLS, human_type, key_gap, key_hold, physical_key
from .mouse import (
    Point,
    RawMouse,
    click_target,
    human_click,
    human_idle,
    human_move,
    plan_move,
    plan_stroke,
    stroke_duration,
)
from .world import Action, ACTION, PageStalled, StaleElement, StealthWorldError, Worlds, bounded

# The action engine and the Playwright patching import Playwright itself, so
# they are resolved on first use: importing this package stays as cheap as the
# foundation modules it re-exports.
_ENGINE_NAMES = ('Human', 'Target', 'Resolved', 'RawFallback', 'CursorState')
_PATCH_NAMES = (
    'humanize_browser',
    'humanize_browser_async',
    'patch_page',
    'patch_page_async',
    'patch_context',
    'patch_browser',
    'patch_context_async',
    'patch_browser_async',
    'original',
    'MIN_PLAYWRIGHT',
)


def __getattr__(name):
    if name in _ENGINE_NAMES:
        from . import engine

        return getattr(engine, name)
    if name in _PATCH_NAMES:
        from . import patch

        return getattr(patch, name)
    if name in ('engine', 'patch'):
        import importlib

        return importlib.import_module('.' + name, __name__)
    raise AttributeError('module %r has no attribute %r' % (__name__, name))


def __dir__():
    return sorted(set(globals()) | set(__all__))


__all__ = [
    # modules
    'config',
    'errors',
    'fields',
    'injected',
    'keyboard',
    'mouse',
    'world',
    'engine',
    'patch',
    # config
    'HumanConfig',
    'HumanConfigOverrides',
    'HumanPreset',
    'resolve_config',
    'merge_config',
    'rand',
    'rand_int',
    'rand_range',
    'rand_int_range',
    'rand_log',
    'rand_lognormal',
    'sleep_ms',
    # errors
    'ActionabilityError',
    'ElementNotAttachedError',
    'ElementNotVisibleError',
    'ElementNotStableError',
    'ElementNotEnabledError',
    'ElementNotEditableError',
    'ElementNotReceivingEventsError',
    'ElementTargetChangedError',
    'StealthDomError',
    'UnsupportedHumanizeSelectorError',
    'StealthWorldUnavailableError',
    'StealthEvaluationError',
    # fields
    'FieldKindError',
    'classify',
    'allows_mistype',
    'datetime_parts',
    # injected
    'find_injected_literal',
    'build_install_js',
    'InjectedScriptNotFoundError',
    # mouse
    'Point',
    'RawMouse',
    'plan_stroke',
    'plan_move',
    'stroke_duration',
    'click_target',
    'human_move',
    'human_click',
    'human_idle',
    # keyboard
    'SHIFT_SYMBOLS',
    'NEARBY_KEYS',
    'physical_key',
    'key_gap',
    'key_hold',
    'human_type',
    # world
    'Worlds',
    'Action',
    'ACTION',
    'bounded',
    'PageStalled',
    'StaleElement',
    'StealthWorldError',
    # engine
    'Human',
    'Target',
    'Resolved',
    'RawFallback',
    'CursorState',
    # patch
    'humanize_browser',
    'humanize_browser_async',
    'patch_page',
    'patch_page_async',
    'patch_context',
    'patch_browser',
    'patch_context_async',
    'patch_browser_async',
    'original',
    'MIN_PLAYWRIGHT',
]
