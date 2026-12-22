from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS

from app.raffle import why_not

DAY = date(2026, 6, 15)


def R(**kw):
    base = dict(drawn_at=None, permanent=False, start_date=date(2026, 6, 1), end_date=date(2026, 6, 30),
                min_eur_per_g=Decimal('0'), max_scope='purchase', max_tickets=None, combinable=True)
    base.update(kw)
    return NS(**base)


def test_basic_ok():
    assert why_not(R(), 'in', 1000, None, DAY, None) is None


def test_only_income():
    assert why_not(R(), 'out', 1000, None, DAY, None) == 'nur Einnahmen'


def test_period_and_permanent():
    assert why_not(R(), 'in', 1000, None, date(2026, 7, 1), None) == 'beendet'
    assert why_not(R(), 'in', 1000, None, date(2026, 5, 31), None) == 'noch nicht gestartet'
    assert why_not(R(permanent=True, start_date=None, end_date=None), 'in', 1000, None, date(2030, 1, 1), None) is None


def test_price_per_gram_threshold():
    r = R(min_eur_per_g=Decimal('10'))
    assert why_not(r, 'in', 5000, Decimal('5'), DAY, None) is None
    assert why_not(r, 'in', 4999, Decimal('5'), DAY, None) == 'unter Mindestpreis'
    assert why_not(r, 'in', 5000, None, DAY, None) == 'Menge fehlt'


def test_contact_required_for_contact_scope():
    assert why_not(R(max_scope='contact'), 'in', 1000, None, DAY, None) == 'Kontakt fehlt'
    assert why_not(R(max_scope='contact'), 'in', 1000, None, DAY, 3) is None


def test_drawn_is_closed():
    assert why_not(R(drawn_at=object()), 'in', 1000, None, DAY, None) == 'bereits ausgelost'
