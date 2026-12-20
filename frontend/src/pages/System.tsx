import { useTools } from "../api/hooks";
import type { JsonSchemaProp } from "../api/types";
import { ArchitectureDiagram } from "../components/ArchitectureDiagram";
import { Badge, Card, ErrorState, PageHeader, Spinner } from "../components/ui";

function typeOf(p: JsonSchemaProp): string {
  if (p.enum) return p.enum.map(String).join(" | ");
  if (p.anyOf) return p.anyOf.map(typeOf).join(" | ");
  return p.type ?? "any";
}

export function SystemPage() {
  const tools = useTools();
  return (
    <>
      <PageHeader title="System" subtitle="How a ticket flows through EduDesk, and the tools the agents may use." />
      <Card title="Architecture">
        <ArchitectureDiagram />
      </Card>
      <Card title="Tool catalogue" className="mt-6">
        {tools.isPending ? (
          <Spinner />
        ) : tools.error ? (
          <ErrorState error={tools.error} />
        ) : (
          <ul className="grid gap-4 md:grid-cols-2">
            {tools.data.map((t) => {
              const props = Object.entries(t.parameters.properties ?? {});
              const required = new Set(t.parameters.required ?? []);
              return (
                <li key={t.name} className="rounded-md border border-gray-200 p-4">
                  <div className="flex items-center justify-between gap-2">
                    <p className="font-mono text-sm font-semibold text-gray-900">{t.name}</p>
                    {t.side_effecting ? (
                      <Badge tone="warning"><span aria-hidden>⏸</span>needs approval</Badge>
                    ) : (
                      <Badge>read-only</Badge>
                    )}
                  </div>
                  <p className="mt-1 text-sm text-gray-600">{t.description}</p>
                  {props.length > 0 && (
                    <table className="mt-3 w-full text-xs">
                      <tbody>
                        {props.map(([name, p]) => (
                          <tr key={name} className="border-t border-gray-100">
                            <td className="py-1 pr-2 font-mono text-gray-900">
                              {name}
                              {required.has(name) && <span className="text-red-700" title="required">*</span>}
                            </td>
                            <td className="py-1 text-gray-600">{typeOf(p)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Card>
    </>
  );
}
