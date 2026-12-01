import hashlib
import hmac
import os
import secrets
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional

import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import Date, ForeignKey, Integer, String, create_engine, select
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    sessionmaker,
)

from entry_parser import parse_entry

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./bolokhata.db")
SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
TOKEN_DAYS = 7

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))


class Entry(Base):
    """One ledger line. Positive amount = credit (udhaar), negative = repaid."""

    __tablename__ = "entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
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


# ---------- Passwords and tokens ----------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt_hex, hash_hex = stored.split("$")
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 200_000)
    return hmac.compare_digest(digest.hex(), hash_hex)


def create_token(user_id: int) -> str:
    payload = {
        "sub": str(user_id),
        "exp": datetime.now(timezone.utc) + timedelta(days=TOKEN_DAYS),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")


bearer = HTTPBearer(auto_error=False)


def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise HTTPException(status_code=401, detail="Login required")
    try:
        payload = jwt.decode(creds.credentials, SECRET_KEY, algorithms=["HS256"])
        user = db.get(User, int(payload["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid or expired login")
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired login")
    return user


# ---------- Request models ----------

class AuthIn(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)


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


# ---------- Helpers (always scoped to one user) ----------

def known_names(db: Session, user: User) -> list:
    return list(db.scalars(select(Entry.name).where(Entry.user_id == user.id).distinct()).all())


def compute_balances(db: Session, user: User) -> list:
    totals, dues = {}, {}
    for e in db.scalars(select(Entry).where(Entry.user_id == user.id)).all():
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


# ---------- Routes ----------

@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/auth/register", status_code=201)
def register(body: AuthIn, db: Session = Depends(get_db)):
    username = body.username.strip().lower()
    if db.scalars(select(User).where(User.username == username)).first():
        raise HTTPException(status_code=409, detail="Username already taken")
    user = User(username=username, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"token": create_token(user.id), "username": user.username}


@app.post("/auth/login")
def login(body: AuthIn, db: Session = Depends(get_db)):
    username = body.username.strip().lower()
    user = db.scalars(select(User).where(User.username == username)).first()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid username or password")
    return {"token": create_token(user.id), "username": user.username}


@app.post("/parse")
def parse(body: ParseIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return parse_entry(body.text, known_names(db, user))


@app.post("/entries", status_code=201)
def create_entry(body: EntryIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    name = body.name.strip()
    for existing in known_names(db, user):
        if existing.lower() == name.lower():
            name = existing
            break
    signed = body.amount if body.type == "credit" else -body.amount
    entry = Entry(user_id=user.id, name=name, amount=signed, entry_date=date.today(), due=body.due)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {"id": entry.id, "name": entry.name, "amount": entry.amount, "due": entry.due}


@app.get("/entries")
def list_entries(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(
        select(Entry).where(Entry.user_id == user.id).order_by(Entry.id.desc())
    ).all()
    return [
        {"id": e.id, "name": e.name, "amount": e.amount, "date": e.entry_date, "due": e.due}
        for e in rows
    ]


@app.delete("/entries/last")
def undo_last(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    last = db.scalars(
        select(Entry).where(Entry.user_id == user.id).order_by(Entry.id.desc())
    ).first()
    if last is None:
        raise HTTPException(status_code=404, detail="No entries to undo")
    db.delete(last)
    db.commit()
    return {"removed": last.id}


@app.get("/balances")
def balances(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return compute_balances(db, user)


@app.get("/balances/{name}")
def balance_of(name: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    for row in compute_balances(db, user):
        if row["name"].lower() == name.lower():
            return row
    return {"name": name, "balance": 0, "due": None, "overdue": False}


@app.get("/overdue")
def overdue(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [row for row in compute_balances(db, user) if row["overdue"]]


@app.get("/summary")
def summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    today_entries = db.scalars(
        select(Entry).where(Entry.user_id == user.id, Entry.entry_date == date.today())
    ).all()
    credit = sum(e.amount for e in today_entries if e.amount > 0)
    repaid = -sum(e.amount for e in today_entries if e.amount < 0)
    return {"credit": credit, "repaid": repaid}


FRONTEND = Path(__file__).resolve().parent.parent / "index.html"


@app.get("/", include_in_schema=False)
def frontend():
    return FileResponse(FRONTEND)