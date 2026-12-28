"""Vercel Python Serverless entrypoint for FiscalTracker FastAPI app."""

from __future__ import annotations

from src.api.main import app

__all__ = ["app"]
