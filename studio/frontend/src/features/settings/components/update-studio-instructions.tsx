// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { SegmentedPill } from "@/components/segmented-control";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import { useT } from "@/i18n";
import { Tick02Icon } from "@/lib/tick-icon";
import { cn } from "@/lib/utils";
import {
  ArrowUpRight01Icon,
} from "@hugeicons/core-free-icons";
import { Copy01Icon } from "@/lib/copy-icon";
import { HugeiconsIcon } from "@hugeicons/react";
import type { ReactElement } from "react";
import { useId, useState } from "react";

const STUDIO_FORK_CLONE_CMD =
  "git clone --branch main https://github.com/NovNovikov/unsloth.git";
const STUDIO_LOCAL_INSTALL_UNIX_CMD = "./install.sh --local";
const STUDIO_LOCAL_INSTALL_WINDOWS_CMD = ".\\install.ps1 --local";
const STUDIO_FORK_UPDATE_WINDOWS_CMD = "py -3 .\\update_fork.py";
const STUDIO_FORK_UPDATE_UNIX_CMD = "python3 ./update_fork.py";
const STUDIO_FORK_DOCS = "https://github.com/NovNovikov/unsloth#-advanced-installation";
const STUDIO_DOCKER_UPDATE_CMD =
  "docker exec <container> unsloth-studio-update";

const STUDIO_DOCKER_VOLUME = "unsloth-studio";
const projectsDockerVolume = (index: number) =>
  `unsloth-projects${index ? `-${index + 1}` : ""}`;

const inContainerShell = (path: string) =>
  /^[\w./-]+$/.test(path) ? path : `'${path}'`;

// exec, not docker cp after a stop: a --rm container is gone once stopped, and cp skips a tmpfs.
function dockerCopyCommand(image: string, read: string, volume: string): string {
  // A used volume is refused, not merged: a -wal file landing beside its databases replaces their rows.
  const write = `if ls -A /data | grep -q .; then echo Nothing copied: volume ${volume} already has data. Use another volume name here and in docker run. >&2; exit 1; fi; tar -x -C /data`;
  return `docker exec <container> sh -c "supervisorctl stop studio >&2; ${read}" | docker run --rm -i -v ${volume}:/data --entrypoint sh ${image} -c "${write}"`;
}

function dockerCopyDataCommands(docker: DockerInstall, home: string): string[] {
  const { image, ephemeralProjects = [], ephemeralSkills: skills } = docker;
  const readHome = `tar -c -C ${inContainerShell(home)} .`;
  const readSkills = skills
    ? ` -C ${inContainerShell(skills.slice(0, skills.lastIndexOf("/")))} skills`
    : "";
  return [
    dockerCopyCommand(image, readHome + readSkills, STUDIO_DOCKER_VOLUME),
    ...ephemeralProjects.map((folder, index) => {
      const readProjects = `tar -c -C ${inContainerShell(folder)} .`;
      return dockerCopyCommand(image, readProjects, projectsDockerVolume(index));
    }),
  ];
}

function dockerVolumeOptions(docker: DockerInstall): string {
  const { ephemeralHome, ephemeralProjects = [], modelVolumes = [] } = docker;
  // Chats know a project by its full path, so it goes back where it was.
  return [
    ...(ephemeralHome ? [`${STUDIO_DOCKER_VOLUME}:${ephemeralHome}`] : []),
    ...ephemeralProjects.map((folder, index) => `${projectsDockerVolume(index)}:${folder}`),
    ...modelVolumes,
  ]
    .map((volume) => (/^[\w.:/-]+$/.test(volume) ? `-v ${volume}` : `-v "${volume}"`))
    .join(" ");
}

const DOCS_INSTALL_URL = "https://unsloth.ai/docs/get-started/install";
const DOCS_UPDATING_URL =
  "https://unsloth.ai/docs/get-started/install/updating";
const DOCS_MAC_URL = "https://unsloth.ai/docs/get-started/install/mac";
const DOCS_WINDOWS_URL =
  "https://unsloth.ai/docs/get-started/install/windows-installation";
const DOCS_LINUX_URL = "https://unsloth.ai/docs/get-started/install/linux";
const DOCS_DOCKER_URL = "https://unsloth.ai/docs/get-started/install/docker";
const DOCS_AMD_URL = "https://unsloth.ai/docs/get-started/install/amd";

export type UpdateShell = "windows" | "unix";
export type UpdateInstallSource =
  | "pypi"
  | "editable"
  | "local_path"
  | "vcs"
  | "local_repo"
  | "docker"
  | "unknown";
export type DockerInstall = {
  image: string;
  updater: boolean;
  ephemeralHome?: string;
  ephemeralProjects?: string[];
  ephemeralSkills?: string;
  modelVolumes?: string[];
};
type UpdateInstallSourceState = UpdateInstallSource | "loading";

function CopyableCommand({
  command,
  copyLabel,
}: {
  command: string;
  copyLabel: string;
}): ReactElement {
  const t = useT();
  const { copied, copy } = useCopyFeedback(2000);

  return (
    <div className="flex min-w-0 items-stretch overflow-hidden rounded-full border border-border bg-muted/40">
      <input
        type="text"
        readOnly={true}
        value={command}
        className="min-w-0 flex-1 bg-transparent px-2 py-1.5 font-mono text-ui-11 text-foreground outline-none"
        title={command}
        aria-label={t("settings.about.update.commandText", {
          label: copyLabel,
        })}
      />
      <button
        type="button"
        onClick={() => void copy(command)}
        className="flex shrink-0 items-center justify-center border-l border-border px-2 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        title={
          copied
            ? t("settings.about.update.copied")
            : t("settings.about.update.copyCommand")
        }
        aria-label={
          copied
            ? t("settings.about.update.commandCopied", { label: copyLabel })
            : t("settings.about.update.copyNamedCommand", {
                label: copyLabel,
              })
        }
      >
        {copied ? (
          <HugeiconsIcon
            icon={Tick02Icon}
            className="size-4 text-emerald-600"
          />
        ) : (
          <HugeiconsIcon icon={Copy01Icon} className="size-4" />
        )}
      </button>
    </div>
  );
}

function DocsLink({
  href,
  label,
}: {
  href: string;
  label: string;
}): ReactElement {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-0.5 font-medium text-muted-foreground hover:text-foreground"
    >
      {label}
      <HugeiconsIcon icon={ArrowUpRight01Icon} className="size-3" />
    </a>
  );
}

function UpdateDocsLinks(): ReactElement {
  const t = useT();
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground leading-relaxed">
      {t("settings.about.update.docs")}
      <DocsLink
        href={DOCS_INSTALL_URL}
        label={t("settings.about.update.docsInstall")}
      />
      <DocsLink
        href={DOCS_UPDATING_URL}
        label={t("settings.about.update.docsUpdating")}
      />
      <DocsLink
        href={DOCS_MAC_URL}
        label={t("settings.about.update.docsMac")}
      />
      <DocsLink
        href={DOCS_WINDOWS_URL}
        label={t("settings.about.update.docsWindows")}
      />
      <DocsLink
        href={DOCS_LINUX_URL}
        label={t("settings.about.update.docsLinux")}
      />
      <DocsLink
        href={DOCS_DOCKER_URL}
        label={t("settings.about.update.docsDocker")}
      />
      <DocsLink
        href={DOCS_AMD_URL}
        label={t("settings.about.update.docsAmd")}
      />
    </p>
  );
}

function ShellToggleButton({
  active,
  label,
  pillGroup,
  onClick,
}: {
  active: boolean;
  label: string;
  pillGroup: string;
  onClick: () => void;
}): ReactElement {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={cn(
        "relative inline-flex h-8 items-center justify-center rounded-full px-3.5 text-ui-12 font-medium transition-colors",
        active
          ? "text-foreground"
          : "cursor-pointer text-muted-foreground hover:text-foreground",
      )}
    >
      {active && <SegmentedPill group={pillGroup} />}
      {label}
    </button>
  );
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: keep source-specific update guidance in one component so the command matrix stays visible.
export function UpdateStudioInstructions({
  className,
  defaultShell,
  installSource,
  docker,
  showTitle = true,
}: {
  className?: string;
  defaultShell: UpdateShell;
  installSource?: UpdateInstallSourceState | null;
  docker?: DockerInstall | null;
  showTitle?: boolean;
}): ReactElement {
  const t = useT();
  const pillId = useId();
  const [shellOverride, setShellOverride] = useState<UpdateShell | null>(null);
  const shell = shellOverride ?? defaultShell;
  const windows = shell === "windows";

  if (installSource === "docker" && docker) {
    const modelsLost = Boolean(docker.modelVolumes?.length);
    return (
      <div className={cn("flex flex-col gap-3", className)}>
        {showTitle ? (
          <p className="shrink-0 whitespace-nowrap text-sm font-semibold font-heading">
            {t("settings.about.update.title")}
          </p>
        ) : null}
        <p className="text-xs text-muted-foreground leading-relaxed">
          {t("settings.about.update.dockerInstallDetected")}
        </p>
        {docker.updater ? (
          <>
            <p className="text-xs text-muted-foreground leading-relaxed">
              {t("settings.about.update.dockerUpdateInPlace")}
            </p>
            <CopyableCommand
              command={STUDIO_DOCKER_UPDATE_CMD}
              copyLabel={t("settings.about.update.dockerUpdateCommand")}
            />
          </>
        ) : null}
        {docker.ephemeralHome ? (
          <>
            <p className="text-xs text-amber-600 dark:text-amber-400 leading-relaxed">
              {t("settings.about.update.dockerDataNotKept")}
            </p>
            <p className="text-xs text-muted-foreground leading-relaxed">
              {t("settings.about.update.dockerCopyData")}
            </p>
            {dockerCopyDataCommands(docker, docker.ephemeralHome).map((command) => (
              <CopyableCommand
                key={command}
                command={command}
                copyLabel={t("settings.about.update.dockerCopyDataCommand")}
              />
            ))}
          </>
        ) : null}
        {modelsLost ? (
          <p className="text-xs text-amber-600 dark:text-amber-400 leading-relaxed">
            {t("settings.about.update.dockerModelsNotKept")}
          </p>
        ) : null}
        <p className="text-xs text-muted-foreground leading-relaxed">
          {t(
            docker.ephemeralHome
              ? "settings.about.update.dockerPullThenAddVolume"
              : modelsLost
                ? "settings.about.update.dockerPullAndAddVolume"
                : "settings.about.update.dockerPullThenRecreate",
          )}
        </p>
        <CopyableCommand
          command={`docker pull ${docker.image}`}
          copyLabel={t("settings.about.update.dockerPullCommand")}
        />
        {docker.ephemeralHome || modelsLost ? (
          <CopyableCommand
            command={dockerVolumeOptions(docker)}
            copyLabel={t("settings.about.update.dockerVolumeOption")}
          />
        ) : null}
        <UpdateDocsLinks />
      </div>
    );
  }

  return (
    <div className={cn("flex flex-col gap-3", className)}>
      <div className="flex items-center justify-between gap-3">
        {showTitle ? (
          <p className="text-sm font-semibold font-heading">
            {t("settings.about.update.title")}
          </p>
        ) : null}
        <div className="hub-tab-toggle inline-flex h-8 shrink-0 items-center rounded-full">
          <ShellToggleButton
            active={!windows}
            label="MacOS / Linux"
            pillGroup={`${pillId}-shell`}
            onClick={() => setShellOverride("unix")}
          />
          <ShellToggleButton
            active={windows}
            label="Windows"
            pillGroup={`${pillId}-shell`}
            onClick={() => setShellOverride("windows")}
          />
        </div>
      </div>
      <p className="text-xs font-semibold">NovNovikov/unsloth · main</p>
      <p className="text-xs text-muted-foreground leading-relaxed">
        Первичная установка из исходников (если репозитория ещё нет):
      </p>
      <CopyableCommand command={STUDIO_FORK_CLONE_CMD} copyLabel="Git clone" />
      <CopyableCommand command="cd unsloth" copyLabel="Checkout" />
      <CopyableCommand
        command={windows ? STUDIO_LOCAL_INSTALL_WINDOWS_CMD : STUDIO_LOCAL_INSTALL_UNIX_CMD}
        copyLabel={t("settings.about.update.localInstallerCommand")}
      />
      <p className="text-xs text-muted-foreground leading-relaxed">
        Обновление: остановите Studio и выполните в этом репозитории. Скрипт проверит чистоту main,
        обновит её из форка и заново выполнит локальную установку.
      </p>
      <CopyableCommand
        command={windows ? STUDIO_FORK_UPDATE_WINDOWS_CMD : STUDIO_FORK_UPDATE_UNIX_CMD}
        copyLabel={t("settings.about.update.localInstallerCommand")}
      />
      <p className="text-xs text-muted-foreground leading-relaxed">
        {t("settings.about.update.restartAfterUpdate")}
      </p>
      <DocsLink href={STUDIO_FORK_DOCS} label="NovNovikov/unsloth README" />
    </div>
  );
}
