"""Application composition: register concrete modules with infrastructure ports."""


def configure_model_tasks() -> None:
    from app.integrations.llm.gateway import register_task
    from app.modules.interviews import mock_provider as interview_mock
    from app.modules.interviews import prompts as interview_prompts
    from app.modules.interviews.domain.capabilities import register_builtin_card_loader
    from app.modules.knowledge import mock_provider as knowledge_mock
    from app.modules.knowledge import prompts as knowledge_prompts
    from app.modules.knowledge.service import load_builtin_cards
    from app.modules.model_config import mock_provider as connection_mock
    from app.modules.model_config import prompts as connection_prompts
    from app.modules.positions import mock_provider as position_mock
    from app.modules.positions import prompts as position_prompts
    from app.modules.reports import mock_provider as report_mock
    from app.modules.reports import prompts as report_prompts
    from app.modules.resumes import mock_provider as resume_mock
    from app.modules.resumes import prompts as resume_prompts

    register_builtin_card_loader(load_builtin_cards)

    catalogs = (
        (interview_prompts, interview_mock),
        (knowledge_prompts, knowledge_mock),
        (connection_prompts, connection_mock),
        (position_prompts, position_mock),
        (report_prompts, report_mock),
        (resume_prompts, resume_mock),
    )
    for prompts, mock in catalogs:
        for task, system in prompts.SYSTEM.items():
            register_task(task, system, prompts.TASK_LIMITS[task], mock.respond)


def configure_application() -> None:
    """Bind only concrete public services at the outer application boundary."""
    from app.core.deps import register_authenticator
    from app.modules.accounts import service as accounts
    from app.modules.interviews import service as interviews
    from app.modules.interviews.ports import ReportLifecycle, register_report_lifecycle
    from app.modules.jobs import service as jobs
    from app.modules.knowledge import service as knowledge
    from app.modules.model_config import service as models
    from app.modules.positions import service as positions
    from app.modules.reports import service as reports
    from app.modules.resumes import service as resumes

    configure_model_tasks()
    register_authenticator(accounts.authenticate_access)
    accounts.register_setup_initializer(models.seed_environment_model)
    models.register_config_usage_check(interviews.model_config_in_use)
    for kind, module in (
        ("export", accounts),
        ("resume_parse", resumes),
        ("knowledge_generate", knowledge),
    ):
        jobs.register_handler(
            kind,
            validate=module.validate_job,
            execute=module.execute_job,
            fail=module.fail_job,
            outcome=module.job_outcome,
        )
    jobs.register_handler(
        "outline",
        validate=interviews.validate_outline_job,
        execute=interviews.execute_outline_job,
        fail=interviews.fail_outline_job,
    )
    jobs.register_handler(
        "report",
        validate=reports.validate_report_job,
        execute=reports.execute_report_job,
        fail=reports.fail_report_job,
    )
    jobs.register_periodic("cleanup", accounts.cleanup_expired_files)
    jobs.register_periodic("interviews", interviews.sweep_interviews)
    register_report_lifecycle(
        ReportLifecycle(
            by_interview=reports.read_report_for_interview,
            by_id=reports.read_report_by_id,
            ensure=reports.ensure_report,
            invalidate=reports.invalidate_report,
        )
    )
    # Reports are exported while interview records still exist and cleared before
    # the interview foreign-key cascade. All callbacks share one caller transaction.
    for name, module in (
        ("reports", reports),
        ("interviews", interviews),
        ("resumes", resumes),
        ("positions", positions),
        ("knowledge", knowledge),
    ):
        accounts.register_data_owner(
            name,
            export_data=module.export_personal_data,
            clear_data=module.clear_personal_data,
            cleanup_expired=interviews.cleanup_expired_audio if name == "interviews" else None,
        )

    if jobs.settings.task_backend == "celery":
        from app.integrations.queue.celery_client import dispatch_job

        jobs.register_dispatcher(dispatch_job)
