type StructuredExtractionProps = {
  value: unknown;
};

export default function StructuredExtraction({ value }: StructuredExtractionProps) {
  return (
    <details className="structured-extraction" open>
      <summary>Structured extraction</summary>
      {value !== undefined && value !== null
        ? <pre>{JSON.stringify(value, null, 2)}</pre>
        : <p>No structured extraction was recorded for this message.</p>}
    </details>
  );
}
