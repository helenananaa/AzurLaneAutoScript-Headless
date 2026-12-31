"""Carry the installed MailWhite filter intent into the typed input check."""

from contextlib import contextmanager
from functools import wraps

from .semantic.contracts import AlasSemanticActionDeferred


@contextmanager
def installed_mail_selection(setting_type, session):
    """Keep ALAS's settings, ordering and selection loop, including its timeout."""
    execute = getattr(setting_type, '_set_execute', None)
    if not callable(execute) or not callable(getattr(setting_type, '_product_setting_status', None)):
        # The native input port will refuse a batch without its setting result.
        yield
        return
    previous = vars(setting_type).get('_set_execute')

    @wraps(execute)
    def remember(setting, **kwargs):
        device = getattr(getattr(setting, 'main', None), 'device', None)
        if session is None or getattr(device, 'semantic_adapter', None) is not session:
            return execute(setting, **kwargs)
        adapter = session.open()
        context = adapter._mail_context
        if context is None or context.pending_confirmation is not None:
            raise AlasSemanticActionDeferred('邮件筛选不属于本次操作，未提交')
        context.requested_filters = ()
        # Ask Setting to apply its own defaults. MailAll also uses the
        # "contains" keyword, but the selected option comes from "all".
        status = setting._product_setting_status(**kwargs)
        requested = tuple(name for (_, name), button in setting.settings.items() if status.get(button) is True)
        if not requested or len(requested) != len(set(requested)):
            raise AlasSemanticActionDeferred('原版邮件筛选项不明确，未提交')
        # Setting.set() discards False on timeout. No subsequent click can
        # reuse an earlier set(), even if a selection survives on screen.
        if execute(setting, **kwargs) is not True or context is not adapter._mail_context:
            raise AlasSemanticActionDeferred('原版邮件筛选未完成，未领取或清理')
        context.requested_filters = requested
        return True

    setting_type._set_execute = remember
    try:
        yield
    finally:
        if vars(setting_type).get('_set_execute') is remember:
            if previous is None:
                del setting_type._set_execute
            else:
                setting_type._set_execute = previous
