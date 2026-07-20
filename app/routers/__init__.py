from fastapi import APIRouter

from app.routers import config_api, consultation, knowledge, patient, session_state

api_router = APIRouter()
api_router.include_router(knowledge.router)
api_router.include_router(patient.router)
api_router.include_router(consultation.router)
api_router.include_router(config_api.router)
api_router.include_router(session_state.router)
