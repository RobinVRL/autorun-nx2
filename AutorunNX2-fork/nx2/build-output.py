#!/usr/bin/env python3
"""Keep raw compiler output; summarize repetitive warning context on screen."""
import argparse
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys

def run(command, log, summary):
    counts, locations = Counter(), Counter()
    context = False
    errors = False
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding="utf-8", errors="replace", bufsize=1)
    with Path(log).open("w", encoding="utf-8") as raw:
        for line in process.stdout:
            raw.write(line)
            raw.flush()
            if re.search(r"\bwarning:", line, re.I):
                match = re.search(r"\[(-W[^\]]+)\]", line)
                category = match[1] if match else "unclassified"
                counts[category] += 1
                locations[line.strip()] += 1
                context = True
                errors = False
                continue
            if re.search(r"(?:fatal )?error:|undefined reference|multiple definition|\*\*\*", line, re.I):
                context, errors = False, True
            elif re.match(r"\s*\[\s*\d+%\]|(?:g?make)(?:\[\d+\])?:", line):
                context, errors = False, False
            # Retain full source/caret context after errors. Skip warning-only
            # source excerpts and header include stacks in the console.
            if not errors and (context or re.match(r"(?:In file included from |\s+from |.*: In function |.*: At top level:)", line)):
                continue
            print(line, end="", flush=True)
    status = process.wait()
    lines = [f"Compiler warnings: {sum(counts.values())}; build exit code: {status}",
             f"Complete unfiltered compiler output: {log}", "", "Counts by diagnostic:"]
    lines += [f"{count:6} {name}" for name, count in counts.most_common()]
    lines += ["", "Unique diagnostic locations (including repeated count):"]
    lines += [f"{count:6} {message}" for message, count in locations.items()]
    Path(summary).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[warnings] {sum(counts.values())} warnings; details: {summary}; full output: {log}", flush=True)
    for category, count in counts.most_common():
        print(f"  {count:6} {category}", flush=True)
    return status

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", required=True)
    parser.add_argument("--summary", required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command: parser.error("A build command is required")
    sys.exit(run(command, args.log, args.summary))
