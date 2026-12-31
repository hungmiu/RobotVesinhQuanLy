import type { ModuleDef } from "../modules";

export default function ModulePage({ module }: { module: ModuleDef }) {
  return (
    <section>
      <h1>
        {module.code}. {module.name}
      </h1>
      <p>Chưa triển khai.</p>
    </section>
  );
}
