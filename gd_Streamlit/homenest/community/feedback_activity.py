"""Observe foreground use without reloading the user's active page."""

import streamlit as st


_ACTIVITY = st.components.v2.component(
    'homenest_feedback_activity',
    js="""
export default function(component) {
    const { data, setStateValue } = component;
    const state = window.__homenestFeedbackActivity ??= new Map();
    const key = data.scope;
    if (!state.has(key)) state.set(key, {lastInput: Date.now()});
    while (state.size > 5) state.delete(state.keys().next().value);
    const activity = state.get(key);
    let previous = JSON.stringify(data.activity ?? null);
    const emit = () => {
        const value = {
            visible: document.visibilityState === 'visible' && document.hasFocus(),
            quiet: Date.now() - activity.lastInput >= 8000,
            dialog_open: Boolean(document.querySelector('[role="dialog"]')),
        };
        const signature = JSON.stringify(value);
        if (signature !== previous) {
            previous = signature;
            setStateValue('activity', value);
        }
    };
    const interaction = () => { activity.lastInput = Date.now(); emit(); };
    const signals = ['pointerdown', 'keydown', 'wheel', 'touchstart'];
    signals.forEach(event => document.addEventListener(event, interaction, {passive: true, capture: true}));
    document.addEventListener('visibilitychange', emit);
    window.addEventListener('focus', emit);
    window.addEventListener('blur', emit);
    const timer = window.setInterval(emit, 1000);
    emit();
    return () => {
        window.clearInterval(timer);
        signals.forEach(event => document.removeEventListener(event, interaction, {capture: true}));
        document.removeEventListener('visibilitychange', emit);
        window.removeEventListener('focus', emit);
        window.removeEventListener('blur', emit);
    };
}
""",
)


def activity_state(scope):
    previous = st.session_state.get('homenest_feedback_activity', {})
    activity = previous.get('activity') if hasattr(previous, 'get') else getattr(previous, 'activity', None)
    result = _ACTIVITY(key='homenest_feedback_activity', data={'scope': scope, 'activity': activity}, height=0,
                       on_activity_change=lambda: None)
    value = getattr(result, 'activity', None)
    return value if isinstance(value, dict) else {'visible': False, 'quiet': False, 'dialog_open': False}
