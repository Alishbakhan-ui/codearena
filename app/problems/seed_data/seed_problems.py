"""Seed problem definitions for CodeArena.

Each problem has: title, slug, difficulty, statement, input kind (for starter code),
a Python reference solution, 2 public and 8 hidden test inputs.
Expected outputs are NOT typed by hand: they are produced by running the reference
solution, and every test is re-checked at build time.

Run:  python seed_problems.py   -> writes problems.json
"""
import json, random

random.seed(2026)  # deterministic output, so seeding twice gives identical data

# ---------- starter code templates (languages: python, c, cpp) ----------
def starter(kind):
    py = {
        "two_ints": "a, b = map(int, input().split())\n# write your solution here\n",
        "one_int": "n = int(input())\n# write your solution here\n",
        "one_string": "s = input().strip()\n# write your solution here\n",
        "int_array": "n = int(input())\narr = list(map(int, input().split()))\n# write your solution here\n",
    }[kind]
    cpp_body = {
        "two_ints": "long long a, b;\n    cin >> a >> b;",
        "one_int": "long long n;\n    cin >> n;",
        "one_string": "string s;\n    cin >> s;",
        "int_array": "int n;\n    cin >> n;\n    vector<long long> arr(n);\n    for (auto &x : arr) cin >> x;",
    }[kind]
    c_body = {
        "two_ints": "long long a, b;\n    scanf(\"%lld %lld\", &a, &b);",
        "one_int": "long long n;\n    scanf(\"%lld\", &n);",
        "one_string": "static char s[100005];\n    scanf(\"%100000s\", s);",
        "int_array": "int n;\n    scanf(\"%d\", &n);\n    long long *arr = malloc(n * sizeof(long long));\n    for (int i = 0; i < n; i++) scanf(\"%lld\", &arr[i]);",
    }[kind]
    cpp = ("#include <bits/stdc++.h>\nusing namespace std;\n\nint main() {\n    " + cpp_body +
           "\n    // write your solution here\n    return 0;\n}\n")
    c = ("#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n\nint main(void) {\n    " + c_body +
         "\n    // write your solution here\n    return 0;\n}\n")
    return {"python": py, "c": c, "cpp": cpp}

# ---------- helpers to build inputs ----------
def arr_in(a): return f"{len(a)}\n{' '.join(map(str, a))}\n"
def rnd_arr(n, lo, hi): return [random.randint(lo, hi) for _ in range(n)]

# ---------- problems ----------
P = []
def add(title, slug, difficulty, statement, kind, ref, public, hidden):
    P.append(dict(title=title, slug=slug, difficulty=difficulty, statement=statement,
                  kind=kind, ref=ref, public=public, hidden=hidden))

add("Sum of Two Numbers", "sum-of-two", "easy",
    "Read two integers a and b on one line. Print a + b.\n\nConstraints: -10^18 <= a, b <= 10^18.\nInput: a b\nOutput: a single integer.",
    "two_ints",
    "a,b=map(int,input().split())\nprint(a+b)\n",
    ["2 3\n", "-5 10\n"],
    ["0 0\n", "-1 -1\n", "1000000000000000000 1000000000000000000\n", "-1000000000000000000 -1000000000000000000\n",
     "123456789 987654321\n", "-7 7\n", "999999999999 1\n", "5 -100\n"])

add("Even or Odd", "even-or-odd", "easy",
    "Read an integer n. Print EVEN if n is even, otherwise print ODD.\n\nConstraints: -10^18 <= n <= 10^18.",
    "one_int",
    "n=int(input())\nprint('EVEN' if n%2==0 else 'ODD')\n",
    ["4\n", "7\n"],
    ["0\n", "-1\n", "-2\n", "1000000000000000000\n", "999999999999999999\n", "1\n", "-1000000000000000000\n", "123456\n"])

add("Reverse a String", "reverse-string", "easy",
    "Read a string s (no spaces, lowercase and uppercase letters and digits). Print s reversed.\n\nConstraints: 1 <= |s| <= 10^5.",
    "one_string",
    "s=input().strip()\nprint(s[::-1])\n",
    ["hello\n", "Abc123\n"],
    ["a\n", "ab\n", "racecar\n", "ZZZZ\n", "abcdefghijklmnopqrstuvwxyz\n", "A1B2C3\n",
     "x" * 100000 + "\n", "".join(random.choice("abcXYZ019") for _ in range(100000)) + "\n"])

add("Maximum in Array", "max-in-array", "easy",
    "The first line has n, the second line has n integers. Print the largest one.\n\nConstraints: 1 <= n <= 10^5, -10^9 <= value <= 10^9.",
    "int_array",
    "n=int(input())\na=list(map(int,input().split()))\nprint(max(a))\n",
    [arr_in([3, 1, 4, 1, 5]), arr_in([-2, -9, -4])],
    [arr_in([7]), arr_in([-1000000000]), arr_in([1000000000, -1000000000]), arr_in([5, 5, 5, 5]),
     arr_in([0, -1, 0, -1]), arr_in(rnd_arr(1000, -10**9, 10**9)), arr_in(rnd_arr(100000, -10**9, 10**9)),
     arr_in(list(range(100000, 0, -1)))])

add("Factorial", "factorial", "easy",
    "Read n. Print n! (n factorial).\n\nConstraints: 0 <= n <= 20. The answer fits in a 64-bit signed integer.",
    "one_int",
    "import math\nprint(math.factorial(int(input())))\n",
    ["5\n", "0\n"],
    ["1\n", "2\n", "3\n", "10\n", "15\n", "19\n", "20\n", "12\n"])

add("Palindrome Check", "palindrome-check", "easy",
    "Read a string s (lowercase letters only). Print YES if it reads the same forwards and backwards, otherwise NO.\n\nConstraints: 1 <= |s| <= 10^5.",
    "one_string",
    "s=input().strip()\nprint('YES' if s==s[::-1] else 'NO')\n",
    ["level\n", "hello\n"],
    ["a\n", "aa\n", "ab\n", "abcba\n", "abccba\n", "abcdba\n", "a" * 100000 + "\n", "a" * 49999 + "b" + "a" * 50000 + "\n"])

add("N-th Fibonacci", "nth-fibonacci", "medium",
    "Read n. Print the n-th Fibonacci number where F(0)=0, F(1)=1.\n\nConstraints: 0 <= n <= 90. The answer fits in a 64-bit signed integer.",
    "one_int",
    "n=int(input())\na,b=0,1\nfor _ in range(n):\n    a,b=b,a+b\nprint(a)\n",
    ["10\n", "1\n"],
    ["0\n", "2\n", "3\n", "20\n", "50\n", "70\n", "89\n", "90\n"])

add("Count Vowels", "count-vowels", "easy",
    "Read a string s (letters only, any case). Print the number of vowels (a, e, i, o, u, in either case).\n\nConstraints: 1 <= |s| <= 10^5.",
    "one_string",
    "s=input().strip()\nprint(sum(c in 'aeiouAEIOU' for c in s))\n",
    ["hello\n", "XYZ\n"],
    ["a\n", "AEIOU\n", "bcdfg\n", "aeiouAEIOU\n", "Programming\n", "Z\n", "aeiou" * 20000 + "\n",
     "".join(random.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(100000)) + "\n"])

add("Prime Check", "prime-check", "medium",
    "Read n. Print PRIME if n is a prime number, otherwise print NOT PRIME.\n\nConstraints: 1 <= n <= 10^12. A solution that tests every number below n is too slow.",
    "one_int",
    "n=int(input())\nif n<2:\n    print('NOT PRIME')\nelse:\n    i=2;ok=True\n    while i*i<=n:\n        if n%i==0:\n            ok=False;break\n        i+=1\n    print('PRIME' if ok else 'NOT PRIME')\n",
    ["7\n", "10\n"],
    ["1\n", "2\n", "3\n", "4\n", "97\n", "1000000007\n", "999999999989\n", "999999999999\n"])

add("Balanced Brackets", "balanced-brackets", "medium",
    "Read a string made only of the characters ( ) [ ] { }. Print YES if the brackets are balanced and properly nested, otherwise NO.\n\nConstraints: 1 <= |s| <= 10^5.",
    "one_string",
    "s=input().strip()\nst=[];pair={')':'(',']':'[','}':'{'};ok=True\nfor c in s:\n    if c in '([{':\n        st.append(c)\n    else:\n        if not st or st.pop()!=pair[c]:\n            ok=False;break\nprint('YES' if ok and not st else 'NO')\n",
    ["()[]{}\n", "(]\n"],
    ["(\n", ")\n", "([{}])\n", "((()))\n", "(()\n", "{[(])}\n", "(" * 50000 + ")" * 50000 + "\n", "()" * 49999 + "(\n"])

# ---------- build ----------
def run_ref(src, inp):
    import io, sys, contextlib
    out = io.StringIO()
    old = sys.stdin
    sys.stdin = io.StringIO(inp)
    try:
        with contextlib.redirect_stdout(out):
            exec(src, {"__name__": "__ref__"})
    finally:
        sys.stdin = old
    return out.getvalue().strip()

def build():
    out = []
    for p in P:
        assert len(p["public"]) == 2 and len(p["hidden"]) == 8, p["slug"]
        tests = []
        for inp in p["public"]:
            tests.append({"input": inp, "expected_output": run_ref(p["ref"], inp), "is_public": True})
        for inp in p["hidden"]:
            tests.append({"input": inp, "expected_output": run_ref(p["ref"], inp), "is_public": False})
        # self-check: reference solution must pass every one of its own tests
        for t in tests:
            assert run_ref(p["ref"], t["input"]) == t["expected_output"], p["slug"]
        out.append({"title": p["title"], "slug": p["slug"], "difficulty": p["difficulty"],
                    "statement": p["statement"], "starter_code": starter(p["kind"]),
                    "reference_solution": {"language": "python", "code": p["ref"]},
                    "test_cases": tests})
    return out

if __name__ == "__main__":
    data = build()
    with open("problems.json", "w") as f:
        json.dump(data, f, indent=2)
    print(f"{len(data)} problems, " + ", ".join(f"{d['slug']}:{len(d['test_cases'])}" for d in data))
