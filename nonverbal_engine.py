"""
Programmatic Non-Verbal Reasoning generator for SSC CGL.
Creates crisp matplotlib diagrams for Missing Number 3x3 Grids,
Venn Diagrams, and Dice Opposite-Face questions.
"""
from __future__ import annotations

import hashlib
import os
import random
from typing import Dict, List, Optional

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.patches as patches
except ImportError:
    plt = None
    patches = None


def _make_id(stem: str) -> str:
    return hashlib.sha256(stem.encode("utf-8")).hexdigest()[:12]


def _make_grid_question(output_dir: str) -> Dict:
    # Pattern: Row3 = Row1 * Row2 + Row1
    c1 = (random.randint(2, 6), random.randint(3, 6))
    c2 = (random.randint(2, 7), random.randint(2, 6))
    c3 = (random.randint(3, 8), random.randint(2, 5))
    r1 = [c1[0], c2[0], c3[0]]
    r2 = [c1[1], c2[1], c3[1]]
    r3 = [a * b + a for a, b in zip(r1, r2)]
    ans = r3[2]

    q = "Find the missing number (?) in the shown 3×3 matrix."
    exp = f"Rule per column: (Row1 × Row2) + Row1 = Row3. Here ({r1[2]} × {r2[2]}) + {r1[2]} = {ans}."
    vals = list({ans, ans + r1[2], ans - r1[2], ans + 2, ans - 2})
    while len(vals) < 4:
        vals.append(ans + random.randint(3, 9))
    vals = [ans] + [v for v in vals if v != ans][:3]
    random.shuffle(vals)
    opts = [str(v) for v in vals]

    image_path: Optional[str] = None
    if plt is not None and patches is not None:
        os.makedirs(output_dir, exist_ok=True)
        image_path = os.path.join(output_dir, f"grid_{_make_id(exp)}.png")
        fig, ax = plt.subplots(figsize=(3.8, 3.6), dpi=160)
        fig.patch.set_facecolor("#ffffff")
        grid_vals = [
            [str(r1[0]), str(r1[1]), str(r1[2])],
            [str(r2[0]), str(r2[1]), str(r2[2])],
            [str(r3[0]), str(r3[1]), "?"],
        ]
        for row in range(3):
            for col in range(3):
                val = grid_vals[row][col]
                face = "#fee2e2" if val == "?" else "#eff6ff"
                edge = "#dc2626" if val == "?" else "#1e40af"
                rect = patches.Rectangle((col, 2 - row), 1, 1, facecolor=face, edgecolor=edge, linewidth=2)
                ax.add_patch(rect)
                ax.text(
                    col + 0.5,
                    2 - row + 0.5,
                    val,
                    ha="center",
                    va="center",
                    fontsize=18,
                    fontweight="bold",
                    color="#dc2626" if val == "?" else "#0f172a",
                )
        ax.set_xlim(0, 3)
        ax.set_ylim(0, 3)
        ax.axis("off")
        ax.set_title("Find the Missing Number (?)", fontsize=11, fontweight="bold", pad=8)
        plt.tight_layout()
        plt.savefig(image_path, bbox_inches="tight")
        plt.close(fig)

    return {
        "id": _make_id(f"grid-{r1}-{r2}"),
        "subject": "reasoning_gi",
        "subtopic": "Missing Number Matrix",
        "question": q,
        "options": opts,
        "correct_option_id": opts.index(str(ans)),
        "explanation": exp,
        "image_path": image_path,
        "source": "python_verified",
    }


def _make_dice_question(output_dir: str) -> Dict:
    # Standard single common face rule:
    # Die 1: [top=A, front=B, right=C], Die 2: [top=A, front=D, right=E]
    nums = [1, 2, 3, 4, 5, 6]
    random.shuffle(nums)
    a, b, c, d, e, hidden = nums
    # In both dice, A is on top -> clockwise/same position rule:
    # Opposite of B is D, opposite of C is E, opposite of A is hidden.
    target_pair = random.choice([(b, d), (c, e), (a, hidden)])
    target, ans = target_pair
    q = f"Two positions of the same dice are shown. Which number is opposite to {target}?"
    exp = f"Common face {a} is at the same top position: {b}↔{d}, {c}↔{e}, so {a}↔{hidden}. Opposite of {target} is {ans}."
    pool = [n for n in nums if n != ans]
    random.shuffle(pool)
    opts_nums = [ans] + pool[:3]
    random.shuffle(opts_nums)
    opts = [str(x) for x in opts_nums]

    image_path: Optional[str] = None
    if plt is not None and patches is not None:
        os.makedirs(output_dir, exist_ok=True)
        image_path = os.path.join(output_dir, f"dice_{_make_id(exp)}.png")
        fig, ax = plt.subplots(figsize=(5.4, 2.8), dpi=160)
        fig.patch.set_facecolor("#ffffff")

        def draw_cube(ox: float, top: int, front: int, right: int, label: str) -> None:
            # Top face
            top_poly = patches.Polygon([[ox, 1.2], [ox + 0.8, 1.6], [ox + 1.6, 1.2], [ox + 0.8, 0.8]],
                                       closed=True, facecolor="#dbeafe", edgecolor="#1e3a8a", linewidth=2)
            # Front face
            front_poly = patches.Polygon([[ox, 1.2], [ox + 0.8, 0.8], [ox + 0.8, 0.0], [ox, 0.4]],
                                         closed=True, facecolor="#ffffff", edgecolor="#1e3a8a", linewidth=2)
            # Right face
            right_poly = patches.Polygon([[ox + 0.8, 0.8], [ox + 1.6, 1.2], [ox + 1.6, 0.4], [ox + 0.8, 0.0]],
                                         closed=True, facecolor="#e2e8f0", edgecolor="#1e3a8a", linewidth=2)
            for poly in (top_poly, front_poly, right_poly):
                ax.add_patch(poly)
            ax.text(ox + 0.8, 1.2, str(top), ha="center", va="center", fontsize=14, fontweight="bold")
            ax.text(ox + 0.4, 0.6, str(front), ha="center", va="center", fontsize=14, fontweight="bold")
            ax.text(ox + 1.2, 0.6, str(right), ha="center", va="center", fontsize=14, fontweight="bold")
            ax.text(ox + 0.8, -0.25, label, ha="center", va="center", fontsize=10, color="#334155")

        draw_cube(0.3, a, b, c, "Position 1")
        draw_cube(2.8, a, d, e, "Position 2")
        ax.set_xlim(0, 4.7)
        ax.set_ylim(-0.5, 1.9)
        ax.axis("off")
        ax.set_title("Dice Opposite Face", fontsize=11, fontweight="bold", pad=6)
        plt.tight_layout()
        plt.savefig(image_path, bbox_inches="tight")
        plt.close(fig)

    return {
        "id": _make_id(f"dice-{a}-{b}-{c}-{d}-{e}-{target}"),
        "subject": "reasoning_gi",
        "subtopic": "Dice & Cubes",
        "question": q,
        "options": opts,
        "correct_option_id": opts.index(str(ans)),
        "explanation": exp,
        "image_path": image_path,
        "source": "python_verified",
    }


def generate_nonverbal_questions(
    count: int,
    output_dir: str = "generated_assets",
    seen_ids: Optional[set] = None,
) -> List[Dict]:
    seen = seen_ids if seen_ids is not None else set()
    results: List[Dict] = []
    makers = [_make_grid_question, _make_dice_question]
    for i in range(count * 3):
        if len(results) >= count:
            break
        item = makers[i % len(makers)](output_dir)
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        results.append(item)
    return results


if __name__ == "__main__":
    sample = generate_nonverbal_questions(2)
    for item in sample:
        print(item["subtopic"], "->", item["question"], "img=", item["image_path"])
