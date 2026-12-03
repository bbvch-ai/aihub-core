---
title: Chat with your Data
---

To upload files click the "More" button.

![Click More Button](../../../../media/open_webui/click_more_button.jpeg)

Then select "Upload Files". In the pop up navigate to the files you want to use and upload them.

![Select Upload Files](../../../../media/open_webui/select_upload_files.jpeg)

After uploading the files write ask a question.

![Ask Question with Files](../../../../media/open_webui/ask_question_with_files.jpeg)

The model will use the files to answer the question.

![Answer Using Files](../../../../media/open_webui/answer_using_files.jpeg)

::: tip Several files in one conversation
An AI agent reads the files of the whole conversation on every message, so you can keep asking about a document you
attached earlier, and an edited or regenerated message sees only the files of its own branch. Large documents are read
whole when they fit; otherwise the agent keeps the parts that matter for your question and tells you that its answer is
based on part of the file.
:::

::: tip Zip and 7z archives
You can attach a `.zip` or `.7z` archive, but only the [Universal Agent](../../5_agents/13_universal_agent/) reads it,
and only with Code Interpreter switched on: it unpacks the archive in your code sandbox and opens the files your
question needs. Without Code Interpreter, or with any other agent, the archive is attached but its contents are not
read, and the agent says so.

The agent is told to list an archive before unpacking it, to leave one of more than 500 MB packed, and never to run a
script from it. These are instructions to the model, not limits: in testing it has unpacked a larger archive and has
followed a README that told it to run a script. What stops a command is your confirmation, which every command needs
unless an administrator turned it off for the profile. Read the command before you approve it.
:::

::: tip Point an agent at company knowledge with #
Type `#` in the message box to pick one of the company's knowledge collections. The agent searches it for your question
and cites what it finds, but only if your roles let you read the collection.
:::

::: tip Too large for the model
If your message itself, for example a long pasted text, is larger than the model can take at all, the agent says so in
the chat instead of failing with an error. Shorten the message or split it up.
:::

Click on a reference to view which parts where used to answer the question.

![Click Reference Citation](../../../../media/open_webui/click_reference_citation.jpeg)

The citation gives a clear rundown of the different parts used to generate the answer.

![Citation Details](../../../../media/open_webui/citation_details_displayed.jpeg)
