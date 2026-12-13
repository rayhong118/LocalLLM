from sqlalchemy import Table, Column, Integer, String, Text, DateTime, ForeignKey, Boolean
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from datetime import datetime, timezone

Base = declarative_base()

# Many-to-many association between Tasks and Contexts
task_contexts = Table(
    'task_contexts',
    Base.metadata,
    Column('task_id', Integer, ForeignKey('tasks.id', ondelete='CASCADE'), primary_key=True),
    Column('context_id', Integer, ForeignKey('contexts.id', ondelete='CASCADE'), primary_key=True)
)

class Task(Base):
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, index=True)
    prompt = Column(Text, nullable=False)
    status = Column(String, default="PENDING", index=True) # PENDING, RUNNING, SUCCESS, PARTIAL_SUCCESS, NO_RESULT, FAILED, CANCELLED (legacy COMPLETED)
    
    # Scheduling fields
    frequency = Column(String, default="ONCE") # ONCE, DAILY, WEEKLY, MONTHLY
    hour_of_day = Column(Integer, nullable=True) # 0-23
    day_of_week = Column(Integer, nullable=True) # 0-6 (0=Mon, 6=Sun)
    day_of_month = Column(Integer, nullable=True) # 1-31
    weekday_only = Column(Boolean, default=False)
    next_run_at = Column(DateTime, nullable=True)
    started_at = Column(DateTime, nullable=True)
    
    parent_id = Column(Integer, ForeignKey("tasks.id"), nullable=True, index=True)
    silent_if_no_result = Column(Boolean, default=False)
    max_history_runs = Column(Integer, nullable=True)

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), index=True)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    outputs = relationship("Output", back_populates="task", cascade="all, delete-orphan", lazy="selectin")
    contexts = relationship("Context", secondary=task_contexts, backref="tasks", lazy="joined")

class Output(Base):
    __tablename__ = "outputs"

    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), index=True)
    content = Column(Text)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    task = relationship("Task", back_populates="outputs")

class Context(Base):
    __tablename__ = "contexts"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
