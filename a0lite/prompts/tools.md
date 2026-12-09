You can call tools. To call one, end your message with a block like this and stop writing:

<tool_call>
{"name": "tool name", "arguments": {"argument": "value"}}
</tool_call>

The result comes back in the next message inside <tool_response> tags. Call one tool at a time and wait for its result.

The tools, each described by its name, description and the JSON schema of its arguments:

{tools}
