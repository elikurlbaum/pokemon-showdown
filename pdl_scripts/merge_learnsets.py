import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CHAMPIONS_FILE = ROOT / "data/mods/champions/learnsets.backup.ts"
NATIONAL_FILE = ROOT / "data/learnsets.backup.ts"
POKEDEX_FILE = ROOT / "data/pokedex.ts"
OUTPUT_FILE = ROOT / "data/mods/pdl/learnsets.ts"


def find_matching_brace(text, opening):
    """Find the matching closing brace, ignoring strings and comments."""
    depth = 0
    i = opening
    state = "normal"

    while i < len(text):
        char = text[i]
        following = text[i + 1] if i + 1 < len(text) else ""

        if state == "line_comment":
            if char == "\n":
                state = "normal"
        elif state == "block_comment":
            if char == "*" and following == "/":
                state = "normal"
                i += 1
        elif state in ("single", "double", "template"):
            quote = {"single": "'", "double": '"', "template": "`"}[state]
            if char == "\\":
                i += 1
            elif char == quote:
                state = "normal"
        elif char == "/" and following == "/":
            state = "line_comment"
            i += 1
        elif char == "/" and following == "*":
            state = "block_comment"
            i += 1
        elif char == "'":
            state = "single"
        elif char == '"':
            state = "double"
        elif char == "`":
            state = "template"
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return i

        i += 1

    raise ValueError(f"No matching closing brace at position {opening}")


def find_matching_array_bracket(text, opening):
    depth = 0
    i = opening
    state = "normal"

    while i < len(text):
        char = text[i]
        following = text[i + 1] if i + 1 < len(text) else ""

        if state == "line_comment":
            if char == "\n":
                state = "normal"
        elif state == "block_comment":
            if char == "*" and following == "/":
                state = "normal"
                i += 1
        elif state in ("single", "double", "template"):
            quote = {"single": "'", "double": '"', "template": "`"}[state]
            if char == "\\":
                i += 1
            elif char == quote:
                state = "normal"
        elif char == "/" and following == "/":
            state = "line_comment"
            i += 1
        elif char == "/" and following == "*":
            state = "block_comment"
            i += 1
        elif char == "'":
            state = "single"
        elif char == '"':
            state = "double"
        elif char == "`":
            state = "template"
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return i

        i += 1

    raise ValueError(f"No matching closing bracket at position {opening}")


def parse_object_table(path, table_name):
    source = path.read_text(encoding="utf-8")
    declaration = re.search(rf"\b{re.escape(table_name)}\s*(?::[^=]*)?=\s*\{{", source)
    if not declaration:
        raise ValueError(f"Could not find {table_name} object in {path}")

    table_opening = source.find("{", declaration.start())
    table_closing = find_matching_brace(source, table_opening)
    body = source[table_opening + 1:table_closing]
    objects = {}
    pos = 0

    while pos < len(body):
        match = re.search(r"(?m)^\s*([a-zA-Z0-9_-]+)\s*:\s*\{", body[pos:])
        if not match:
            break

        name = match.group(1)
        opening = pos + match.end() - 1
        closing = find_matching_brace(body, opening)
        objects[name] = body[opening:closing + 1]
        pos = closing + 1

    return objects


def to_id(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def parse_prevos():
    pokedex = parse_object_table(POKEDEX_FILE, "Pokedex")
    prevos = {}

    for species_id, block in pokedex.items():
        match = re.search(r"\bprevo\s*:\s*['\"]([^'\"]+)['\"]", block)
        if match:
            prevos[species_id] = to_id(match.group(1))

    return prevos


def learnset_details(block):
    match = re.search(r"(?m)^[ \t]*learnset\s*:\s*\{", block)
    if not match:
        return None, set(), {}

    opening = block.find("{", match.start())
    closing = find_matching_brace(block, opening)
    learnset_body = block[opening + 1:closing]
    moves = {}

    for move_match in re.finditer(
        r"(?m)^[ \t]*([a-zA-Z0-9_-]+)\s*:\s*\[([^\]\n]*)\]",
        learnset_body,
    ):
        sources = re.findall(r"['\"]([^'\"]+)['\"]", move_match.group(2))
        moves[move_match.group(1)] = sources

    return (opening, closing), set(moves), moves


def clean_block(block):
    event_data_count = 0
    while True:
        match = re.search(r"(?m)^[ \t]*eventData\s*:\s*\[", block)
        if not match:
            break

        opening = block.index("[", match.start())
        closing = find_matching_array_bracket(block, opening)
        end = closing + 1
        while end < len(block) and block[end] in " \t":
            end += 1
        if end < len(block) and block[end] == ",":
            end += 1
        if end < len(block) and block[end] == "\r":
            end += 1
        if end < len(block) and block[end] == "\n":
            end += 1

        block = block[:match.start()] + block[end:]
        event_data_count += 1

    details, _, _ = learnset_details(block)
    normalized_move_count = 0
    if details is not None:
        opening, closing = details
        learnset_body, normalized_move_count = re.subn(
            r'(?m)^([ \t]*[a-zA-Z0-9_-]+\s*:\s*)\[[^\]\n]*\](,?[ \t]*)$',
            r'\1["9M"]\2',
            block[opening + 1:closing],
        )
        block = block[:opening + 1] + learnset_body + block[closing:]

    return block, event_data_count, normalized_move_count


def add_inherited_moves(block, inherited_moves):
    details, existing_move_ids, _ = learnset_details(block)
    if details is None:
        return block, 0

    opening, closing = details
    additions = {
        move_id: sources
        for move_id, sources in inherited_moves.items()
        if move_id not in existing_move_ids
    }
    if not additions:
        return block, 0

    line_start = block.rfind("\n", 0, block.find("learnset", opening)) + 1
    learnset_indent = re.match(r"[ \t]*", block[line_start:]).group()
    move_indent = learnset_indent + "\t"
    inserted = "".join(
        f"{move_indent}{move_id}: {json.dumps(sources)},\n"
        for move_id, sources in sorted(additions.items())
    )

    return block[:closing] + inserted + block[closing:], len(additions)


def main():
    champions = parse_object_table(CHAMPIONS_FILE, "Learnsets")
    national = parse_object_table(NATIONAL_FILE, "Learnsets")
    prevos = parse_prevos()

    if not champions or not national:
        raise RuntimeError("Parsing failed; output was not written.")

    merged = dict(champions)
    champions_ids = set(champions)
    added_pokemon = 0
    for species_id, block in national.items():
        if species_id not in merged:
            merged[species_id] = block
            added_pokemon += 1

    inherited_move_count = 0
    for species_id, block in list(merged.items()):
        if species_id in champions_ids:
            continue

        ancestor_ids = []
        seen = {species_id}
        ancestor_id = prevos.get(species_id)

        while ancestor_id and ancestor_id not in seen:
            seen.add(ancestor_id)
            ancestor_ids.append(ancestor_id)
            ancestor_id = prevos.get(ancestor_id)

        inherited_moves = {}
        for ancestor_id in ancestor_ids:
            ancestor_block = merged.get(ancestor_id)
            if ancestor_block is None:
                continue
            _, _, ancestor_moves = learnset_details(ancestor_block)
            for move_id in ancestor_moves:
                inherited_moves.setdefault(move_id, ["9M"])

        merged[species_id], added_moves = add_inherited_moves(block, inherited_moves)
        inherited_move_count += added_moves

    event_data_count = 0
    normalized_move_count = 0
    for species_id, block in merged.items():
        merged[species_id], removed_events, normalized_moves = clean_block(block)
        event_data_count += removed_events
        normalized_move_count += normalized_moves

    lines = [
        "export const Learnsets: import('../../../sim/dex-species').ModdedLearnsetDataTable = {"
    ]
    for species_id, block in merged.items():
        lines.append(f"    {species_id}: {{")
        for line in block.splitlines()[1:-1]:
            lines.append("    " + line.strip() if line.strip() else "")
        lines.append("    },")
    lines.extend(["};", ""])

    output = "\n".join(lines)
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(output, encoding="utf-8")

    print(f"Champions Pokémon preserved: {len(champions)}")
    print(f"National Dex Pokémon added: {added_pokemon}")
    print(f"Total Pokémon: {len(merged)}")
    print(f"Pre-evolution moves added: {inherited_move_count}")
    print(f"eventData properties removed: {event_data_count}")
    print(f"Move arrays normalized to 9M: {normalized_move_count}")
    print(f"Output written to: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
