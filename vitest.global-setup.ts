import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

// Tests create temporary trees (some with deliberately broken symlinks) and do not
// all remove them. Give the run its own TMPDIR and delete it afterwards, so nothing
// is left behind where a plugin host or another tool might scan it.
export default function setup(): () => void {
  const root = mkdtempSync(path.join(tmpdir(), "sbv2-bridge-tests-"));
  process.env.TMPDIR = root;
  return () => rmSync(root, { recursive: true, force: true });
}
