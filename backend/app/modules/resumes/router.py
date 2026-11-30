from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import current_user
from app.core.principals import Actor as User
from app.core.schemas import SuccessOutput
from app.modules.resumes import service
from app.modules.resumes.schemas import ResumeList, ResumeOutput, ResumePatch, ResumeRetryInput

router = APIRouter(tags=["简历"])


@router.post("/resumes", status_code=202, response_model=ResumeOutput)
async def upload_resume(
    file: UploadFile = File(),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.upload_resume(
        name=file.filename or "resume",
        body=await file.read(service.MAX_FILE_SIZE + 1),
        user=user,
        db=db,
    )


@router.post("/resumes/{resume_id}/retry", status_code=202, response_model=ResumeOutput)
async def retry_resume(
    resume_id: str,
    data: ResumeRetryInput,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.retry_resume(resume_id=resume_id, data=data, user=user, db=db)


@router.get("/resumes", response_model=ResumeList)
async def list_resumes(
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_resumes(cursor=cursor, limit=limit, user=user, db=db)


@router.get("/resumes/{resume_id}", response_model=ResumeOutput)
async def detail(
    resume_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.detail(resume_id=resume_id, user=user, db=db)


@router.get("/resumes/{resume_id}/file", response_class=FileResponse)
async def original_file(
    resume_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    path, mime, name = await service.original_file(resume_id=resume_id, user=user, db=db)
    return FileResponse(path, media_type=mime, filename=name, content_disposition_type="inline")


@router.patch("/resumes/{resume_id}", response_model=ResumeOutput)
async def patch_resume(
    resume_id: str,
    data: ResumePatch,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.patch_resume(resume_id=resume_id, data=data, user=user, db=db)


@router.delete("/resumes/{resume_id}", response_model=SuccessOutput)
async def delete_resume(
    resume_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.delete_resume(resume_id=resume_id, user=user, db=db)
