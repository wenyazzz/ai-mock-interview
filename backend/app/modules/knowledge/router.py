from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import current_user
from app.core.principals import Actor as User
from app.modules.knowledge import service
from app.modules.knowledge.schemas import (
    AskInput,
    AskOutput,
    BaseInput,
    BaseList,
    BaseOutput,
    BasePatch,
    Difficulty,
    DocumentDetail,
    DocumentInput,
    DocumentList,
    DocumentOutput,
    GenerationInput,
    GenerationList,
    GenerationOutput,
    QuestionInput,
    QuestionList,
    QuestionOutput,
    QuestionPatch,
    QuestionStatus,
    QuestionType,
    SearchInput,
    SearchOutput,
)

router = APIRouter(tags=["知识库与题库"])


@router.get("/knowledge-bases", response_model=BaseList)
async def list_bases(
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_bases(limit=limit, offset=offset, user=user, db=db)


@router.post("/knowledge-bases", response_model=BaseOutput, status_code=201)
async def create_base(
    body: BaseInput, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.create_base(body=body, user=user, db=db)


@router.post("/knowledge-bases/import-builtin", response_model=BaseList)
async def import_builtin(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await service.import_builtin(user=user, db=db)


@router.get("/knowledge-bases/{base_id}", response_model=BaseOutput)
async def get_base(
    base_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.get_base(base_id=base_id, user=user, db=db)


@router.patch("/knowledge-bases/{base_id}", response_model=BaseOutput)
async def patch_base(
    base_id: str,
    body: BasePatch,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.patch_base(base_id=base_id, body=body, user=user, db=db)


@router.delete("/knowledge-bases/{base_id}", status_code=204)
async def delete_base(
    base_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.delete_base(base_id=base_id, user=user, db=db)


@router.get("/knowledge-bases/{base_id}/documents", response_model=DocumentList)
async def list_documents(
    base_id: str,
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_documents(
        base_id=base_id, limit=limit, offset=offset, user=user, db=db
    )


@router.post("/knowledge-bases/{base_id}/texts", response_model=DocumentOutput, status_code=201)
async def add_text(
    base_id: str,
    body: DocumentInput,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.add_text(base_id=base_id, body=body, user=user, db=db)


@router.post("/knowledge-bases/{base_id}/documents", response_model=DocumentOutput, status_code=201)
async def upload_document(
    base_id: str,
    file: UploadFile = File(...),
    title: str = Form("", max_length=200),
    source_url: str = Form("", max_length=2000),
    source_version: str = Form("", max_length=100),
    license: str = Form("", max_length=200),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.upload_document(
        base_id=base_id,
        name=file.filename or "document",
        raw=await file.read(service.MAX_FILE_SIZE + 1),
        title=title,
        source_url=source_url,
        source_version=source_version,
        license=license,
        user=user,
        db=db,
    )


@router.get("/knowledge-documents/{document_id}", response_model=DocumentDetail)
async def get_document(
    document_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.get_document(document_id=document_id, user=user, db=db)


@router.delete("/knowledge-documents/{document_id}", status_code=204)
async def delete_document(
    document_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.delete_document(document_id=document_id, user=user, db=db)


@router.post("/knowledge-bases/{base_id}/search", response_model=SearchOutput)
async def search(
    base_id: str,
    body: SearchInput,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.search(base_id=base_id, body=body, user=user, db=db)


@router.post("/knowledge-bases/{base_id}/ask", response_model=AskOutput)
async def ask(
    base_id: str,
    body: AskInput,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.ask(base_id=base_id, body=body, user=user, db=db)


@router.get("/knowledge-bases/{base_id}/questions", response_model=QuestionList)
async def list_questions(
    base_id: str,
    q: str = Query("", max_length=200),
    status: QuestionStatus | None = None,
    difficulty: Difficulty | None = None,
    question_type: QuestionType | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_questions(
        base_id=base_id,
        q=q,
        status=status,
        difficulty=difficulty,
        question_type=question_type,
        limit=limit,
        offset=offset,
        user=user,
        db=db,
    )


@router.post("/knowledge-bases/{base_id}/questions", response_model=QuestionOutput, status_code=201)
async def create_question(
    base_id: str,
    body: QuestionInput,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_question(base_id=base_id, body=body, user=user, db=db)


@router.patch("/questions/{question_id}", response_model=QuestionOutput)
async def patch_question(
    question_id: str,
    body: QuestionPatch,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.patch_question(question_id=question_id, body=body, user=user, db=db)


@router.delete("/questions/{question_id}", status_code=204)
async def delete_question(
    question_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.delete_question(question_id=question_id, user=user, db=db)


@router.post(
    "/knowledge-bases/{base_id}/generate", response_model=GenerationOutput, status_code=202
)
async def start_generation(
    base_id: str,
    body: GenerationInput,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.start_generation(base_id=base_id, body=body, user=user, db=db)


@router.get("/knowledge-bases/{base_id}/generations", response_model=GenerationList)
async def list_generations(
    base_id: str,
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_generations(base_id=base_id, limit=limit, user=user, db=db)


@router.get("/knowledge-generations/{generation_id}", response_model=GenerationOutput)
async def get_generation(
    generation_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.get_generation(generation_id=generation_id, user=user, db=db)


@router.post(
    "/knowledge-generations/{generation_id}/retry", response_model=GenerationOutput, status_code=202
)
async def retry_generation(
    generation_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.retry_generation(generation_id=generation_id, user=user, db=db)
