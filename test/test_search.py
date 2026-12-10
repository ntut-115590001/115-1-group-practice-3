import unittest
from unittest.mock import patch

from src.search import (
    Course,
    SearchProblem,
    backtracking_search,
    benchmark_problem,
    compare_searches,
    exhaustive_search,
)


def course(code, credits, *slots, seats=1):
    return Course(code, credits, frozenset(slots), seats)


class SearchTests(unittest.TestCase):
    def test_second_meeting_conflict_prunes_only_the_invalid_schedules(self):
        problem = SearchProblem(
            required=(course("R", 2, "12"),),
            candidates=(
                course("A", 2, "13", "14"),
                course("B", 2, "22", "14"),
                course("C", 2, "31"),
            ),
            min_credits=4,
            max_credits=6,
        )
        expected = {
            ("A", "R"), ("B", "R"), ("C", "R"),
            ("A", "C", "R"), ("B", "C", "R"),
        }
        self.assertEqual(backtracking_search(problem).schedules, expected)
        self.assertEqual(exhaustive_search(problem).schedules, expected)

    def test_seats_blocked_slots_and_inclusive_credit_bounds(self):
        problem = SearchProblem(
            required=(course("R", 2, "12"),),
            candidates=(
                course("A", 2, "21"),
                course("B", 3, "22"),
                course("FULL", 2, "23", seats=0),
                course("BLOCKED", 2, "24", "7c"),
                course("CONFLICT", 2, "12"),
            ),
            min_credits=4,
            max_credits=5,
            blocked_slots=frozenset({"7c"}),
        )
        pair = compare_searches(problem)
        self.assertTrue(pair.same_schedules)
        self.assertEqual(pair.exhaustive.schedules, {("A", "R"), ("B", "R")})

    def test_impossible_required_courses(self):
        for required in (
            (course("FULL", 2, "21", seats=-1),),
            (course("BLOCKED", 2, "7c"),),
            (course("R", 2, "21"), course("S", 2, "21")),
            (course("TOO_MANY_CREDITS", 5, "22"),),
        ):
            with self.subTest(required=required):
                problem = SearchProblem(
                    required, (course("A", 1, "51"),), 0, 4, frozenset({"7c"})
                )
                pair = compare_searches(problem)
                self.assertTrue(pair.same_schedules)
                self.assertEqual(pair.exhaustive.schedules, set())
                self.assertEqual(pair.exhaustive.nodes, 2)
                self.assertEqual(pair.backtracking.nodes, 1)

    def test_empty_schedule_and_unreachable_minimum(self):
        pair = compare_searches(SearchProblem((), (), 0, 0))
        self.assertTrue(pair.same_schedules)
        self.assertEqual(pair.exhaustive.schedules, {()})
        self.assertEqual(pair.exhaustive.nodes, 1)
        self.assertEqual(pair.backtracking.nodes, 1)

        problem = SearchProblem((), (course("A", 1, "11"),), 2, 3)
        pair = compare_searches(problem)
        self.assertTrue(pair.same_schedules)
        self.assertEqual(pair.backtracking.schedules, set())
        self.assertEqual(pair.backtracking.nodes, 1)

    def test_benchmark_sizes_agree_on_full_solution_sets(self):
        for size, expected_count in ((8, 13), (12, 99), (16, 202)):
            with self.subTest(size=size):
                problem = benchmark_problem(size)
                self.assertEqual(len(problem.candidates), size)
                pair = compare_searches(problem)
                self.assertTrue(pair.same_schedules)
                self.assertEqual(len(pair.exhaustive.schedules), expected_count)
                self.assertEqual(pair.exhaustive.nodes, 2 ** size)
                self.assertLess(pair.backtracking.nodes, pair.exhaustive.nodes)

    def test_timeout_keeps_partial_results_and_skips_set_verification(self):
        problem = SearchProblem((), (course("A", 1, "11"), course("B", 1, "12")), 0, 3)
        ticks = (
            0.0, 0.1, 0.2, 1.1, 1.2,            # Exhaustive stops before the third node.
            10.0, 10.1, 10.2, 10.3, 10.4, 10.5,  # Backtracking completes all four nodes.
        )
        with patch("src.search.perf_counter", side_effect=ticks):
            pair = compare_searches(problem, time_limit=1.0)
        self.assertFalse(pair.exhaustive.completed)
        self.assertEqual(pair.exhaustive.nodes, 2)
        self.assertEqual(pair.exhaustive.schedules, {(), ("A",)})
        self.assertTrue(pair.backtracking.completed)
        self.assertEqual(pair.backtracking.nodes, 4)
        self.assertIsNone(pair.same_schedules)

    def test_invalid_ranges_duplicate_codes_slots_and_time_limit(self):
        with self.assertRaises(ValueError):
            SearchProblem((), (), 4, 3)
        with self.assertRaises(ValueError):
            SearchProblem((course("A", 1, "11"),), (course("A", 1, "21"),), 0, 6)
        with self.assertRaises(ValueError):
            course("A", 1, "81")
        with self.assertRaises(ValueError):
            SearchProblem((), (), 0, 0, frozenset({"1d"}))
        with self.assertRaises(ValueError):
            compare_searches(SearchProblem((), (), 0, 0), time_limit=float("nan"))


if __name__ == "__main__":
    unittest.main()
