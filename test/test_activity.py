import unittest
from datetime import date

from src import schedule as sc


class TestActivity(unittest.TestCase):
    def test_activity_fills_its_slots(self):
        table = {day + period: [] for day in sc.DAYS for period in sc.PERIODS}

        sc.add_activity(table, 'A01', date(2026, 12, 5), ['7', '8'])

        self.assertEqual(table['67'], ['A01'])
        self.assertEqual(table['68'], ['A01'])
        self.assertEqual(table['66'], [])

    def test_same_activity_twice_appears_once(self):
        table = {day + period: [] for day in sc.DAYS for period in sc.PERIODS}

        sc.add_activity(table, 'A01', date(2026, 12, 5), ['7', '8'])
        sc.add_activity(table, 'A01', date(2026, 12, 5), ['7', '8'])

        self.assertEqual(table['67'], ['A01'])