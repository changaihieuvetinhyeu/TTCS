type Props = {
  retrievalMeta?: Record<string, any>;
  graph?: Record<string, any> | null;
};

export default function DebugPanel({ retrievalMeta, graph }: Props) {
  if (!retrievalMeta && !graph) return null;

  return (
    <details className="debug-panel">
      <summary>Debug</summary>
      {retrievalMeta ? <pre>{JSON.stringify(retrievalMeta, null, 2)}</pre> : null}
      {graph ? <pre>{JSON.stringify(graph, null, 2)}</pre> : null}
    </details>
  );
}