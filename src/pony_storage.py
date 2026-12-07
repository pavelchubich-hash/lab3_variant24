"""SQLite data access layer using PonyORM for Variant 24."""

import time
from pony.orm import (
    Database,
    Optional,
    PrimaryKey,
    Required,
    Set,
    db_session,
    select,
)

TIME_WINDOW_SECONDS = 300
SQLITE_TIMEOUT_SECONDS = 30.0
EMPTY_COUNT = 0
FIRST_ID = 1
NEXT_ID_STEP = 1
STATUS_WAITING = "waiting"
STATUS_PROCESSING = "processing"

db = Database()


class Person(db.Entity):
    """Person entity representing client session identity."""

    _table_ = "person"
    identifier = PrimaryKey(int)
    created = Required(int)
    ip = Required(str)
    platform = Required(str)
    user_agent = Required(str)
    commands = Set("Command")


class Command(db.Entity):
    """Command entity storing asynchronous computation requests."""

    _table_ = "command"
    identifier = PrimaryKey(int)
    created = Required(int)
    data = Optional(str)
    person = Required(Person)
    tags = Optional(str)
    status = Required(str)
    triggered = Required(int)
    results = Set("Result")


class Result(db.Entity):
    """Result entity containing computation output or error."""

    _table_ = "result"
    identifier = PrimaryKey(int)
    created = Required(int)
    result = Optional(str)
    status = Required(str)
    exception = Optional(str)
    command = Required(Command)


def _command_to_tuple(cmd: Command) -> tuple:
    """Convert Command entity instance to plain tuple."""
    return (
        cmd.identifier,
        cmd.created,
        cmd.data,
        cmd.person.identifier,
        cmd.tags,
        cmd.status,
        cmd.triggered,
    )


def _result_to_tuple(res: Result) -> tuple:
    """Convert Result entity instance to plain tuple."""
    return (
        res.identifier,
        res.created,
        res.result,
        res.status,
        res.exception,
        res.command.identifier,
    )


def init_database(filename: str = ":memory:") -> None:
    """Bind database to SQLite provider and generate table mapping."""
    if db.provider is None:
        db.bind(
            provider="sqlite",
            filename=filename,
            create_db=True,
            timeout=SQLITE_TIMEOUT_SECONDS,
        )
        db.generate_mapping(create_tables=True)


@db_session
def clear_all() -> None:
    """Remove all records from database tables."""
    Result.select().delete(bulk=True)
    Command.select().delete(bulk=True)
    Person.select().delete(bulk=True)


@db_session
def create_person(
    identifier: int,
    ip: str,
    platform: str,
    user_agent: str,
    created: int = None,
) -> int:
    """Create or update a person record in database."""
    if created is None:
        created = int(time.time())
    person_row = Person.get(identifier=identifier)
    if person_row:
        person_row.ip = ip
        person_row.platform = platform
        person_row.user_agent = user_agent
        person_row.created = created
    else:
        Person(
            identifier=identifier,
            created=created,
            ip=ip,
            platform=platform,
            user_agent=user_agent,
        )
    return identifier


@db_session
def delete_person(identifier: int) -> bool:
    """Delete a person and cascaded entities by identifier."""
    person_row = Person.get(identifier=identifier)
    if person_row:
        for cmd in list(person_row.commands):
            for res in list(cmd.results):
                res.delete()
            cmd.delete()
        person_row.delete()
        return True
    return False


@db_session
def get_persons() -> list:
    """Retrieve all persons converted to tuples."""
    persons = select(p for p in Person).order_by(Person.identifier)[:]
    return [
        (p.identifier, p.created, p.ip, p.platform, p.user_agent)
        for p in persons
    ]


@db_session
def create_command(
    identifier: int,
    data: str,
    person: int,
    tags: str,
    status: str,
    triggered: int,
    created: int = None,
) -> int:
    """Create or update a command record in database."""
    if created is None:
        created = int(time.time())
    person_row = Person.get(identifier=person)
    if not person_row:
        person_row = Person(
            identifier=person,
            created=created,
            ip="127.0.0.1",
            platform="Linux",
            user_agent="Default",
        )
    cmd = Command.get(identifier=identifier)
    if cmd:
        cmd.data = data
        cmd.person = person_row
        cmd.tags = tags
        cmd.status = status
        cmd.triggered = triggered
        cmd.created = created
    else:
        Command(
            identifier=identifier,
            created=created,
            data=data,
            person=person_row,
            tags=tags,
            status=status,
            triggered=triggered,
        )
    return identifier


@db_session
def delete_command(identifier: int) -> bool:
    """Delete a command and its results by identifier."""
    cmd = Command.get(identifier=identifier)
    if cmd:
        for res in list(cmd.results):
            res.delete()
        cmd.delete()
        return True
    return False


@db_session
def get_command_by_id(identifier: int):
    """Retrieve single command tuple by identifier or None."""
    cmd = Command.get(identifier=identifier)
    if cmd:
        return _command_to_tuple(cmd)
    return None


@db_session
def get_commands_by_person(person: int) -> list:
    """Retrieve commands associated with a given person."""
    cmds = select(
        c for c in Command if c.person.identifier == person
    ).order_by(Command.identifier)[:]
    return [_command_to_tuple(cmd) for cmd in cmds]


@db_session
def get_all_commands() -> list:
    """Retrieve all command records."""
    cmds = select(c for c in Command).order_by(Command.identifier)[:]
    return [_command_to_tuple(cmd) for cmd in cmds]


@db_session
def get_pending_commands() -> list:
    """Retrieve commands with status equal to waiting or processing."""
    cmds = select(
        c for c in Command
        if c.status in (STATUS_WAITING, STATUS_PROCESSING)
    ).order_by(Command.identifier)[:]
    return [_command_to_tuple(cmd) for cmd in cmds]


@db_session
def update_command_status(identifier: int, status: str) -> bool:
    """Update status field of a command record."""
    cmd = Command.get(identifier=identifier)
    if cmd:
        cmd.status = status
        return True
    return False


@db_session
def create_result(
    identifier,
    result: str,
    status: str,
    exception: str,
    command: int,
    created: int = None,
) -> int:
    """Create a new result record linked to an existing command."""
    if created is None:
        created = int(time.time())
    cmd = Command.get(identifier=command)
    if not cmd:
        raise ValueError("Command not found")
    if identifier is None:
        existing_ids = select(r.identifier for r in Result)[:]
        identifier = (
            max(existing_ids) + NEXT_ID_STEP
            if len(existing_ids) > EMPTY_COUNT
            else FIRST_ID
        )
    Result(
        identifier=identifier,
        created=created,
        result=result,
        status=status,
        exception=exception,
        command=cmd,
    )
    return identifier


@db_session
def get_results_by_command(command: int) -> list:
    """Retrieve result records associated with a command."""
    results = select(
        r for r in Result if r.command.identifier == command
    ).order_by(Result.identifier)[:]
    return [_result_to_tuple(res) for res in results]


@db_session
def get_all_results() -> list:
    """Retrieve all result records."""
    results = select(r for r in Result).order_by(Result.identifier)[:]
    return [_result_to_tuple(res) for res in results]


@db_session
def select_report_data() -> list:
    """Execute join and projection according to formula 24."""
    threshold = int(time.time()) - TIME_WINDOW_SECONDS
    results = select(r for r in Result if r.created > threshold)[:]
    return [(r.command.tags, r.result) for r in results]
