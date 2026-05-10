import {
  isStructuredRobotConfig,
  ROBOT_TYPE_LABELS,
  ARM_PLATFORM_LABELS,
  TRAINING_TARGET_LABELS,
} from "@/lib/robot-config";

interface RobotConfigDisplayProps {
  config: Record<string, unknown> | null;
}

export function RobotConfigDisplay({ config }: RobotConfigDisplayProps) {
  if (!config) return null;

  if (isStructuredRobotConfig(config)) {
    return (
      <div className="space-y-1 text-sm">
        <p>
          <span className="text-muted-foreground">Type:</span>{" "}
          {ROBOT_TYPE_LABELS[config.robot_type]}
        </p>
        {config.arm_platform && (
          <p>
            <span className="text-muted-foreground">Arm:</span>{" "}
            {ARM_PLATFORM_LABELS[config.arm_platform]}
            {config.custom_arm_name && (
              <span className="text-sm text-muted-foreground"> ({config.custom_arm_name})</span>
            )}
          </p>
        )}
        {config.cameras.length > 0 && (
          <div>
            <span className="text-muted-foreground">Cameras:</span>{" "}
            {config.cameras
              .map(
                (c: {
                  name: string;
                  type?: string;
                  width?: number | null;
                  height?: number | null;
                  fps?: number | null;
                  module_slug?: string | null;
                }) => {
                  const specs: string[] = [c.name];
                  if (c.module_slug) specs.push(`[${c.module_slug}]`);
                  if (c.type) specs.push(`(${c.type})`);
                  if (c.width && c.height) specs.push(`${c.width}x${c.height}`);
                  if (c.fps) specs.push(`${c.fps}fps`);
                  return specs.join(" ");
                },
              )
              .join(", ")}
          </div>
        )}
        {config.training_target && (
          <p>
            <span className="text-muted-foreground">Target:</span>{" "}
            {TRAINING_TARGET_LABELS[config.training_target]}
          </p>
        )}
        {config.arm_dof != null && (
          <p>
            <span className="text-muted-foreground">DOF:</span>{" "}
            {config.arm_dof}
          </p>
        )}
      </div>
    );
  }

  return (
    <pre className="text-xs font-mono bg-surface rounded-lg p-3 overflow-x-auto whitespace-pre-wrap">
      {JSON.stringify(config, null, 2)}
    </pre>
  );
}
