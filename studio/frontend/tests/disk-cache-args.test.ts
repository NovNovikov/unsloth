import assert from "node:assert/strict";
import { test } from "node:test";
import { diskCacheLimit, diskCacheState, withDiskCacheEnabled, withDiskCacheLimit } from "../src/features/model-picker/model-config/disk-cache-args.ts";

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


test("accepted underscore flags have the same policy and editing behavior", () => {
  assert.deepEqual(diskCacheState(["--cache_disk", "other cache"], true, false), { enabled: false, blockedBy: "--cache-disk" });
  assert.deepEqual(diskCacheState(["--no_slot_save_auto"], true, false), { enabled: false, blockedBy: null });
  const args = ["--slot_save_auto", "--slot_save_max_mb", "128", "--no_slot_save_auto", "--top-k", "40"];
  assert.equal(diskCacheLimit(args), 128);
  assert.deepEqual(withDiskCacheEnabled(args, true), ["--slot_save_max_mb", "128", "--top-k", "40"]);
  assert.deepEqual(withDiskCacheEnabled(args, false), ["--slot_save_max_mb", "128", "--top-k", "40", "--no-slot-save-auto"]);
  assert.deepEqual(withDiskCacheLimit(args, 1024), ["--slot_save_auto", "--no_slot_save_auto", "--top-k", "40", "--slot-save-max-mb", "1024"]);
});
