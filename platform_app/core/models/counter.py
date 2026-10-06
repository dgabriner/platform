from platform_app.core.extensions import db


class Counter(db.Model):
    """Simple named counters (e.g. 'visits')."""
    __tablename__ = "counters"

    key = db.Column(db.Text, primary_key=True)
    value = db.Column(db.Integer, nullable=False, default=0)

    @classmethod
    def increment(cls, key: str, by: int = 1) -> int:
        row = db.session.get(cls, key)
        if row is None:
            row = cls(key=key, value=0)
            db.session.add(row)
        row.value = (row.value or 0) + by
        db.session.commit()
        return row.value

    @classmethod
    def get_value(cls, key: str) -> int:
        row = db.session.get(cls, key)
        return row.value if row else 0
