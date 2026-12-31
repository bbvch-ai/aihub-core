interface JsonSchemaProperty {
  maximum?: number
  anyOf?: readonly JsonSchemaProperty[]
}

// Like `schemaMaxLength`: a number field reads its upper bound from the generated SDK schema rather than restating the
// one the API DTO declares, so the two cannot drift apart. A nullable field nests its `maximum` inside `anyOf`.
export const schemaMaximum = (schema: { properties: object }, field: string): number | undefined => {
  const property = (schema.properties as Record<string, JsonSchemaProperty | undefined>)[field]
  return property?.maximum ?? property?.anyOf?.find(option => option.maximum !== undefined)?.maximum
}
