'''Database values for run kinds and statuses.'''

from enum import StrEnum

from sqlalchemy import Enum


def stored_as_value(enum_type: type[StrEnum], name: str) -> Enum:
    '''Renaming a Python enum member leaves its stored value intact.'''
    return Enum(
        enum_type,
        name=name,
        native_enum=False,
        create_constraint=True,
        values_callable=lambda members: [member.value for member in members],
    )
