interface JsonSchemaProperty {
  pattern?: string
  anyOf?: readonly JsonSchemaProperty[]
}

// Like `schemaMaxLength`: a form checks a text field against the pattern the API DTO declares rather than restating
// it, so the two cannot drift apart. A nullable field nests its `pattern` inside `anyOf`.
export const schemaPattern = (schema: { properties: object }, field: string): RegExp | undefined => {
  const property = (schema.properties as Record<string, JsonSchemaProperty | undefined>)[field]
  const pattern = property?.pattern ?? property?.anyOf?.find(option => option.pattern !== undefined)?.pattern
  return pattern === undefined ? undefined : new RegExp(pattern)
}
