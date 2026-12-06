import sys


def two_sum(nums: list[int], target: int) -> tuple[int, int]:
    seen: dict[int, int] = {}
    for i, n in enumerate(nums):
        if target - n in seen:
            return seen[target - n], i
        seen[n] = i
    raise ValueError("no solution")


data = sys.stdin.read().split()
target, nums = int(data[0]), [int(x) for x in data[1:]]
print(*two_sum(nums, target))
