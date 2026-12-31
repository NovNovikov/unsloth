import assert from "node:assert/strict";
import { test } from "node:test";
import { diskCacheLimit, diskCacheState, withDiskCacheLimit } from "../src/features/model-picker/model-config/disk-cache-args.ts";

test("disk limit round trips without disturbing other model arguments", () => {
  const original = ["--top-k", "40", "--slot-save-max-mb", "5000", "--slot-save-incremental"];
  const edited = withDiskCacheLimit(original, 10000);
  assert.deepEqual(edited, ["--top-k", "40", "--slot-save-incremental", "--slot-save-max-mb", "10000"]);
  assert.equal(diskCacheLimit(edited), 10000);
  assert.deepEqual(withDiskCacheLimit(edited, null), ["--top-k", "40", "--slot-save-incremental"]);
  assert.equal(diskCacheLimit(["--slot-save-max-mb", "0"]), 0);
});


test("the visible fork cache follows the selected disk backend", () => {
  assert.deepEqual(diskCacheState([], true, false), { enabled: true, blockedBy: null });
  assert.deepEqual(diskCacheState([], false, false), { enabled: false, blockedBy: null });
  assert.deepEqual(diskCacheState(["--no-slot-save-auto"], true, false), { enabled: false, blockedBy: null });
  assert.deepEqual(diskCacheState(["--cache-disk", "other cache"], true, false), { enabled: false, blockedBy: "--cache-disk" });
  assert.deepEqual(diskCacheState(["-cdisk", "other cache"], true, false), { enabled: false, blockedBy: "-cdisk" });
  assert.deepEqual(diskCacheState([], true, true), { enabled: false, blockedBy: "LLAMA_ARG_CACHE_DISK" });
});
