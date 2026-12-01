from pathlib import Path
from fastapi.responses import FileResponse
import os
from datetime import date
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import Date, Integer, String, create_engine, select
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    sessionmaker,
)

from entry_parser import parse_entry

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./bolokhata.db")
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith(
        "sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


class Entry(Base):
    """One ledger line. Positive amount = credit (udhaar), negative = repaid."""

    __tablename__ = "entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    entry_date: Mapped[date] = mapped_column(Date, default=date.today)
    due: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


Base.metadata.create_all(engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class ParseIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)


class EntryIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    amount: int = Field(gt=0, le=10_000_000)
    type: Literal["credit", "repaid"]
    due: Optional[date] = None


app = FastAPI(title="Bolo Khata API")

# Open for development. We will restrict this to the real website before deploying.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def known_names(db: Session) -> list:
    return list(db.scalars(select(Entry.name).distinct()).all())


def compute_balances(db: Session) -> list:
    totals, dues = {}, {}
    for e in db.scalars(select(Entry)).all():
        totals[e.name] = totals.get(e.name, 0) + e.amount
        if e.due and (e.name not in dues or e.due > dues[e.name]):
            dues[e.name] = e.due
    today = date.today()
    result = []
    for name, total in totals.items():
        if total > 0:
            d = dues.get(name)
            result.append(
                {
                    "name": name,
                    "balance": total,
                    "due": d,
                    "overdue": bool(d and d < today),
                }
            )
    return sorted(result, key=lambda x: -x["balance"])


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/parse")
def parse(body: ParseIn, db: Session = Depends(get_db)):
    return parse_entry(body.text, known_names(db))


@app.post("/entries", status_code=201)
def create_entry(body: EntryIn, db: Session = Depends(get_db)):
    name = body.name.strip()
    for existing in known_names(db):
        if existing.lower() == name.lower():
            name = existing
            break
    signed = body.amount if body.type == "credit" else -body.amount
    entry = Entry(name=name, amount=signed,
                  entry_date=date.today(), due=body.due)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {"id": entry.id, "name": entry.name, "amount": entry.amount, "due": entry.due}


@app.get("/entries")
def list_entries(db: Session = Depends(get_db)):
    rows = db.scalars(select(Entry).order_by(Entry.id.desc())).all()
    return [
        {"id": e.id, "name": e.name, "amount": e.amount,
            "date": e.entry_date, "due": e.due}
        for e in rows
    ]


@app.delete("/entries/last")
def undo_last(db: Session = Depends(get_db)):
    last = db.scalars(select(Entry).order_by(Entry.id.desc())).first()
    if last is None:
        raise HTTPException(status_code=404, detail="No entries to undo")
    db.delete(last)
    db.commit()
    return {"removed": last.id}


@app.get("/balances")
def balances(db: Session = Depends(get_db)):
    return compute_balances(db)


@app.get("/balances/{name}")
def balance_of(name: str, db: Session = Depends(get_db)):
    for row in compute_balances(db):
        if row["name"].lower() == name.lower():
            return row
    return {"name": name, "balance": 0, "due": None, "overdue": False}


@app.get("/overdue")
def overdue(db: Session = Depends(get_db)):
    return [row for row in compute_balances(db) if row["overdue"]]


@app.get("/summary")
def summary(db: Session = Depends(get_db)):
    today_entries = db.scalars(select(Entry).where(
        Entry.entry_date == date.today())).all()
    credit = sum(e.amount for e in today_entries if e.amount > 0)
    repaid = -sum(e.amount for e in today_entries if e.amount < 0)
    return {"credit": credit, "repaid": repaid}


FRONTEND = Path(__file__).resolve().parent.parent / "index.html"


@app.get("/", include_in_schema=False)
def frontend():
    return FileResponse(FRONTEND)
