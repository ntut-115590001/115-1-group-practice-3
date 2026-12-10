"""Compare exhaustive and backtracking searches for feasible timetables (F8)."""
# F8 比較窮舉搜尋與回溯搜尋，找出所有符合限制的課表。

import argparse
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations
from math import isfinite
from statistics import median
from time import perf_counter


DEFAULT_TIME_LIMIT = 5.0
BENCHMARK_SIZES = (8, 12, 16)


def _valid_slot(slot: str) -> bool:
    # The first character is the day and the second is the period. For example, 7c means Sunday, period c.
    # 第一碼是星期，第二碼是節次。例如 7c 代表星期日第 c 節。
    return len(slot) == 2 and slot[0] in "1234567" and slot[1] in "123456789abc"


@dataclass(frozen=True)
class Course:
    # Store every meeting slot of a course so conflicts can be checked across all meetings.
    # 記錄同一門課的所有上課時段，檢查衝堂時每個時段都會算進去。
    code: str
    credits: int
    slots: frozenset[str]
    remaining_seats: int

    def __post_init__(self) -> None:
        if not self.code or self.credits <= 0 or not all(map(_valid_slot, self.slots)):
            raise ValueError(f"課程資料無效：{self.code!r}，須有課號、正學分及有效時段。")


@dataclass(frozen=True)
class SearchProblem:
    # Every schedule must contain the required courses. Candidates are optional.
    # 每份課表都要包含必修課，候選選修則可自由組合。
    required: tuple[Course, ...]
    candidates: tuple[Course, ...]
    min_credits: int
    max_credits: int
    blocked_slots: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not 0 <= self.min_credits <= self.max_credits:
            raise ValueError("學分範圍須符合 0 ≤ 下限 ≤ 上限。")
        if not all(map(_valid_slot, self.blocked_slots)):
            raise ValueError("禁止時段格式錯誤。")
        codes = [course.code for course in self.required + self.candidates]
        if len(codes) != len(set(codes)):
            raise ValueError("每個課號只能出現一次。")


@dataclass
class SearchResult:
    # Each schedule is stored as a sorted tuple of course codes for set comparison.
    # 每份課表用排序後的課號 tuple 表示，方便直接比較可行解集合。
    schedules: set[tuple[str, ...]]
    nodes: int
    elapsed_seconds: float
    completed: bool


@dataclass
class Comparison:
    exhaustive: SearchResult
    backtracking: SearchResult
    same_schedules: bool | None


class _TimeLimitReached(Exception):
    pass


def _valid_time_limit(seconds: float) -> bool:
    return isfinite(seconds) and seconds >= 0


class _SearchRun:
    def __init__(self, time_limit: float) -> None:
        if not _valid_time_limit(time_limit):
            raise ValueError("時間上限須為有限的非負秒數。")
        self.started = perf_counter()
        self.deadline = self.started + time_limit
        self.nodes = 0
        self.schedules: set[tuple[str, ...]] = set()

    def visit_node(self) -> None:
        # Check the deadline before visiting a node, then count that visit.
        # 每次拜訪節點前先確認是否逾時，通過後才把節點數加一。
        if perf_counter() >= self.deadline:
            raise _TimeLimitReached
        self.nodes += 1

    def result(self, completed: bool) -> SearchResult:
        return SearchResult(self.schedules, self.nodes, perf_counter() - self.started, completed)


def _can_add(course: Course, occupied: frozenset[str]) -> bool:
    # A course needs an available seat and no overlap with blocked or occupied slots.
    # 課程須有剩餘名額，且不得占用禁止時段或與已排入的課衝堂。
    return course.remaining_seats > 0 and occupied.isdisjoint(course.slots)


def _schedule_state(
    courses: tuple[Course, ...], blocked_slots: frozenset[str]
) -> tuple[int, frozenset[str]] | None:
    # Start with the blocked slots so the same test catches both kinds of time conflicts.
    # 先把禁止時段放進 occupied，後續用同一個判斷檢查禁止時段與衝堂。
    credits = 0
    occupied = blocked_slots
    for course in courses:
        if not _can_add(course, occupied):
            return None
        credits += course.credits
        occupied = occupied | course.slots
    return credits, occupied


def exhaustive_search(
    problem: SearchProblem, time_limit: float = DEFAULT_TIME_LIMIT
) -> SearchResult:
    """Examine every complete candidate subset, unless the time limit is reached."""
    # Generate one subset at a time, from choosing no electives to choosing every elective.
    # 逐一產生子集，從一門選修都不選，到選入所有候選選修。
    run = _SearchRun(time_limit)
    try:
        for size in range(len(problem.candidates) + 1):
            for selected in combinations(problem.candidates, size):
                run.visit_node()
                # Attach the required courses and check this complete schedule.
                # 把必修課加進這個組合，再檢查整份課表是否可行。
                schedule = problem.required + selected
                state = _schedule_state(schedule, problem.blocked_slots)
                if state is not None and problem.min_credits <= state[0] <= problem.max_credits:
                    run.schedules.add(tuple(sorted(course.code for course in schedule)))
    except _TimeLimitReached:
        # Keep the schedules found before the timeout.
        # 發生逾時時，保留停止前找到的部分可行解。
        return run.result(completed=False)
    return run.result(completed=True)


def backtracking_search(
    problem: SearchProblem, time_limit: float = DEFAULT_TIME_LIMIT
) -> SearchResult:
    """Visit subsets by adding later candidates and prune impossible extensions."""
    run = _SearchRun(time_limit)
    candidates = problem.candidates
    required_codes = tuple(course.code for course in problem.required)
    # Precompute the sum of credits from each candidate onward as an upper bound.
    # 預先算出每個索引之後的候選學分總和，用來估計這個分支最多還能加多少學分。
    remaining_credits = [0] * (len(candidates) + 1)
    for index in range(len(candidates) - 1, -1, -1):
        remaining_credits[index] = candidates[index].credits + remaining_credits[index + 1]

    def visit(
        start: int, selected: tuple[str, ...], occupied: frozenset[str], credits: int
    ) -> None:
        # Prune if taking every remaining elective would still fall short of the minimum.
        # 即使把剩下的選修全加進去也達不到學分下限，就停止搜尋這條分支。
        if credits + remaining_credits[start] < problem.min_credits:
            return
        # Save the current feasible schedule and continue looking for other schedules.
        # 記下目前的可行課表，繼續搜尋還能加入其他選修的組合。
        if credits >= problem.min_credits:
            run.schedules.add(tuple(sorted(required_codes + selected)))
        for index in range(start, len(candidates)):
            # Count each attempted addition. Rejected branches have no descendant visits.
            # 每次嘗試加一門課都算一個節點。若不符合限制，就不走訪這條分支的後續節點。
            run.visit_node()
            course = candidates[index]
            total = credits + course.credits
            if total <= problem.max_credits and _can_add(course, occupied):
                # Continue from the next index so each combination is generated once.
                # 從下一個索引繼續，每個組合只會依同一種選取順序產生一次。
                visit(index + 1, selected + (course.code,), occupied | course.slots, total)

    try:
        # The root contains only required courses. Check it before adding electives.
        # 根節點只有必修課，先確認必修課可行，再嘗試加入選修。
        run.visit_node()
        state = _schedule_state(problem.required, problem.blocked_slots)
        if state is not None and state[0] <= problem.max_credits:
            credits, occupied = state
            visit(0, (), occupied, credits)
    except _TimeLimitReached:
        return run.result(completed=False)
    return run.result(completed=True)


def compare_searches(
    problem: SearchProblem, time_limit: float = DEFAULT_TIME_LIMIT
) -> Comparison:
    exhaustive = exhaustive_search(problem, time_limit)
    backtracking = backtracking_search(problem, time_limit)
    # Compare the full sets only after both searches finish. None means unverified.
    # 兩種方法都完成才比較完整集合。None 表示因逾時而未驗證。
    same_schedules = None
    if exhaustive.completed and backtracking.completed:
        same_schedules = exhaustive.schedules == backtracking.schedules
    return Comparison(exhaustive, backtracking, same_schedules)


def problem_from_project(
    required: Iterable[str], candidates: Iterable[str], min_credits: int,
    max_credits: int, blocked_slots: Iterable[str] = (),
) -> SearchProblem:
    """Build a search input from the project courses and current enrollment."""
    # Import project data only when this adapter is used, so the benchmark can run on its own.
    # 只有需要讀取團隊資料時才匯入專案模組，因此效能實驗可以獨立執行。
    from src.data_management import courses, enrolled_count

    required_codes = set(required)
    candidate_codes = set(candidates) - required_codes
    unknown_codes = (required_codes | candidate_codes) - courses.keys()
    if unknown_codes:
        raise ValueError(f"未知課號：{', '.join(sorted(unknown_codes))}")

    def build_course(code: str) -> Course:
        row = courses[code]
        # Combine all meeting slots and compute how many seats are still available.
        # 合併課程的所有上課時段，再以人數上限減去已選人數取得剩餘名額。
        slots = frozenset(slot for times, _ in row.sections for slot in times)
        return Course(code, row.credit, slots, row.student_limit - enrolled_count(code))

    return SearchProblem(
        tuple(map(build_course, sorted(required_codes))),
        tuple(map(build_course, sorted(candidate_codes))),
        min_credits, max_credits, frozenset(blocked_slots),
    )


def benchmark_problem(size: int) -> SearchProblem:
    """Use a fixed prefix of one candidate pool for each benchmark size."""
    # Use the first 8, 12, or 16 electives from one pool. Keep the required courses and limits fixed.
    # 從同一份選修清單取前 8、12 或 16 門，必修課與限制條件維持相同。
    if size not in BENCHMARK_SIZES:
        raise ValueError("測試資料的候選課數須為 8、12 或 16。")
    required = (
        Course("R01", 3, frozenset({"11", "12"}), 10),
        Course("R02", 2, frozenset({"21"}), 10),
    )
    candidate_data = (
        (2, ("13", "14"), 10), (3, ("14", "15"), 10),
        (2, ("22",), 10),      (3, ("31", "32"), 10),
        (2, ("32", "33"), 10), (2, ("41",), 0),
        (1, ("7c",), 10),      (2, ("11",), 10),
        (2, ("42", "43"), 10), (3, ("43", "44"), 10),
        (2, ("51",), 10),      (1, ("52",), 10),
        (3, ("52", "53"), 10), (2, ("61",), 10),
        (3, ("61", "62"), 10), (2, ("71", "21"), 10),
    )
    candidates = tuple(
        Course(f"E{index:02d}", credits, frozenset(slots), seats)
        for index, (credits, slots, seats) in enumerate(candidate_data[:size], start=1)
    )
    return SearchProblem(required, candidates, 8, 12, frozenset({"7c"}))


def main() -> int:
    parser = argparse.ArgumentParser(description="F8 課表搜尋演算法比較")
    parser.add_argument("--size", type=int, choices=BENCHMARK_SIZES,
                        help="指定一組候選課數，省略時執行三組")
    parser.add_argument("--time-limit", type=float, default=DEFAULT_TIME_LIMIT,
                        help="每次搜尋的時間上限（秒），預設 5")
    parser.add_argument("--repeat", type=int, default=1, help="每組重複次數，預設 1")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat 須至少為 1")
    if not _valid_time_limit(args.time_limit):
        parser.error("--time-limit 須為有限的非負秒數")

    sizes = BENCHMARK_SIZES if args.size is None else (args.size,)
    print(f"每種方法每次上限 {args.time_limit:g} 秒，重複 {args.repeat} 次")
    exit_code = 0
    for size in sizes:
        problem = benchmark_problem(size)
        comparisons = [compare_searches(problem, args.time_limit) for _ in range(args.repeat)]
        print(f"\n候選選修 {size} 門")
        for name, results in (
            ("窮舉", [pair.exhaustive for pair in comparisons]),
            ("回溯", [pair.backtracking for pair in comparisons]),
        ):
            if all(result.completed for result in results):
                # Report the median runtime when every repetition finishes.
                # 每次都完成時，取執行時間的中位數。
                elapsed_ms = median(result.elapsed_seconds for result in results) * 1000
                print(f"  {name}：{results[0].nodes:,} 節點，{elapsed_ms:.3f} ms（中位數），"
                      f"{len(results[0].schedules):,} 組可行解，全部完成")
            else:
                # Print each run separately so incomplete results remain visible.
                # 有逾時時逐次列出結果，讓部分解與完成的結果都有清楚紀錄。
                for index, result in enumerate(results, start=1):
                    status = "完成" if result.completed else "逾時，結果為部分計數"
                    print(f"  {name}第 {index} 次：{result.nodes:,} 節點，"
                          f"{result.elapsed_seconds * 1000:.3f} ms，"
                          f"找到 {len(result.schedules):,} 組，{status}")
        outcomes = [pair.same_schedules for pair in comparisons]
        matching = outcomes.count(True)
        mismatching = outcomes.count(False)
        unverified = outcomes.count(None)
        print(f"  集合驗證：一致 {matching} 次，不一致 {mismatching} 次，逾時未驗證 {unverified} 次")
        # Use exit code 1 for a mismatch and 2 for a timeout without any mismatch.
        # 集合不一致回傳結束碼 1，只有逾時而沒有不一致時回傳 2。
        if mismatching:
            exit_code = 1
        elif unverified and exit_code == 0:
            exit_code = 2
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
