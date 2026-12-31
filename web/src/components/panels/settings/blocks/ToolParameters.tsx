import { useT } from "../../../../i18n";
import { Tag } from "../../../ui/Tag";

type Tr = ReturnType<typeof useT>;
type Schema = Record<string, unknown>;

const isSchema = (value: unknown): value is Schema =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const fieldsOf = (schema: unknown) => (
  isSchema(schema) && isSchema(schema.properties) ? Object.entries(schema.properties) : []
);
/** Of a list, what each item is. */
const inside = (schema: Schema) => (isSchema(schema.items) ? schema.items : schema);

const TYPES = new Set(["string", "integer", "number", "boolean", "array", "object"]);
/** What the list says in words or shows by its shape. */
const SAID = new Set(["type", "description", "title", "enum", "const", "default", "properties", "required", "items", "additionalProperties",
  "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems"]);
const inWords = (schema: Schema): boolean => (
  typeof schema.type === "string" && TYPES.has(schema.type) && Object.keys(schema).every((key) => SAID.has(key))
  && (!isSchema(schema.items) || inWords(schema.items))
);

const plain = (value: unknown) => (typeof value === "string" ? value : JSON.stringify(value));

function limits(schema: Schema, tr: Tr): string[] {
  const range = (least: unknown, most: unknown, key: string) => {
    if (least === undefined && most === undefined) return [];
    if (most === undefined) return least === 0 || least === 1 && key !== "value" ? [] : [tr(`web.tools.${key}_least`, { least: String(least) })];
    return [least === undefined ? tr(`web.tools.${key}_most`, { most: String(most) })
      : tr(`web.tools.${key}_range`, { least: String(least), most: String(most) })];
  };
  return [
    ...range(schema.minimum, schema.maximum, "value"),
    ...range(schema.minLength, schema.maxLength, "length"),
    ...range(schema.minItems, schema.maxItems, "items"),
  ];
}

/** The parameters of a tool, one to a row: what each is called and for, and what it takes. */
export function ToolParameters({ schema }: { schema: Schema }) {
  const tr = useT();
  if (!fieldsOf(schema).length) return <p className="hint">{tr("web.tools.no_parameters")}</p>;
  return <Fields schema={schema} />;
}

function Fields({ schema }: { schema: Schema }) {
  const required = Array.isArray(schema.required) ? schema.required : [];
  return <ul className="tool-params">
    {fieldsOf(schema).map(([name, field]) => <Field key={name} name={name} schema={isSchema(field) ? field : {}}
      required={required.includes(name)} />)}
  </ul>;
}

function Field({ name, schema, required }: { name: string; schema: Schema; required: boolean }) {
  const tr = useT();
  const worded = inWords(schema);
  const item = inside(schema);
  const choices = Array.isArray(item.enum) ? item.enum : [];
  const type = typeof schema.type === "string" && TYPES.has(schema.type) ? tr(`web.tools.type.${schema.type}`) : "";
  const facts = [type, ...limits(schema, tr)].filter(Boolean);
  const set = schema.default !== undefined && schema.default !== null && schema.default !== "";
  return <li>
    <div className="tool-param"><code>{name}</code>
      {required && <Tag>{tr("web.tools.required")}</Tag>}
      {worded && <span>{facts.join(" · ")}</span>}</div>
    {typeof schema.description === "string" && <p>{schema.description}</p>}
    {worded && choices.length > 0 && <p className="tool-choices">{choices.map((choice) => <code key={plain(choice)}>{plain(choice)}</code>)}</p>}
    {worded && set && <p className="hint">{tr("web.tools.default", { value: plain(schema.default) })}</p>}
    {/* What words would get wrong stands as it is sent. */}
    {!worded && <pre>{JSON.stringify(schema, null, 2)}</pre>}
    {worded && fieldsOf(item).length > 0 && <Fields schema={item} />}
  </li>;
}
