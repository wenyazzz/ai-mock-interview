"""Register business model metadata at the composition boundary."""

from app.core.database import JSON_TYPE, Base
from app.modules.accounts.models import AuthSession, DataExport, User, default_user_settings
from app.modules.interviews.models import (
    AnswerAttempt,
    AnswerRevision,
    Interview,
    InterviewTurn,
    TaskSubmission,
    TelemetryEvent,
)
from app.modules.jobs.models import BackgroundJob
from app.modules.knowledge.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeGeneration,
    KnowledgeQuestion,
)
from app.modules.model_config.models import ModelAssignment, ModelConfig
from app.modules.positions.models import JobTarget, Position
from app.modules.reports.models import Feedback, Report, ReportSnapshot
from app.modules.resumes.models import Resume
from app.modules.settings.models import AppSetting

AppSettings = AppSetting

__all__ = ['default_user_settings', 'User', 'AuthSession', 'DataExport', 'AppSetting', 'ModelConfig', 'ModelAssignment', 'Position', 'JobTarget', 'Resume', 'Interview', 'InterviewTurn', 'AnswerAttempt', 'AnswerRevision', 'TaskSubmission', 'TelemetryEvent', 'Report', 'ReportSnapshot', 'Feedback', 'BackgroundJob', 'KnowledgeBase', 'KnowledgeChunk', 'KnowledgeDocument', 'KnowledgeGeneration', 'KnowledgeQuestion', 'Base', 'JSON_TYPE', 'AppSettings']
