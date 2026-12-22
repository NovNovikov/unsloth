import assert from "node:assert/strict";
import { test } from "node:test";
import { diskCacheLimit, withDiskCacheLimit } from "../src/features/model-picker/model-config/disk-cache-args.ts";

test("disk limit round trips without disturbing other model arguments", () => {
  const original = ["--top-k", "40", "--slot-save-max-mb", "5000", "--slot-save-incremental"];
  const edited = withDiskCacheLimit(original, 10000);
  assert.deepEqual(edited, ["--top-k", "40", "--slot-save-incremental", "--slot-save-max-mb", "10000"]);
  assert.equal(diskCacheLimit(edited), 10000);
  assert.deepEqual(withDiskCacheLimit(edited, null), ["--top-k", "40", "--slot-save-incremental"]);
  assert.equal(diskCacheLimit(["--slot-save-max-mb", "0"]), 0);
});
