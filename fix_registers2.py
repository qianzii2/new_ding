"""Fix register calls in _intent_handlers.py"""
import re

content = open('corepkg/runtime/_intent_handlers.py', encoding='utf-8').read()

# Pattern:
# register(ClassNameIntent)\nasync def _do_xxx(
# becomes:
# register(ClassNameIntent)(async def _do_xxx(
# We need to capture: register(ClassNameIntent)\n + async def _do_xxx\n and replace with register(ClassNameIntent)( + async def _do_xxx\n

# Intent class names
intent_classes = [
    'SendTextIntent', 'SendImageIntent', 'SendFileIntent',
    'SendDingIntent', 'SendCardIntent', 'QueryReadStatusIntent', 'RecallMessageIntent',
    'UpdateCardIntent', 'CloseCardIntent', 'DownloadFileIntent', 'RecallDingIntent',
    'BatchSendOTOIntent', 'BatchRecallGroupIntent', 'BatchRecallOTOIntent',
    'ReplyEmotionIntent', 'RecallEmotionIntent',
    'ExecuteAiSkillIntent', 'SetRobotPluginIntent', 'QueryRobotPluginIntent', 'ClearRobotPluginIntent',
    'AddRobotToGroupIntent', 'GetBotListInGroupIntent', 'QueryBotInstanceInGroupIntent',
    'ManageSingleChatStatusIntent', 'SendDingMessageIntent', 'QueryDingReadStatusIntent',
    'StreamingUpdateCardIntent', 'RegisterCardCallbackIntent', 'CreateAndDeliverCardIntent',
    'ListCardTemplatesIntent', 'GetCardTemplateIntent',
]

replacements = 0
for cls_name in intent_classes:
    old = f'register({cls_name})\nasync def '
    new = f'register({cls_name})(async def '
    if old in content:
        content = content.replace(old, new)
        replacements += 1
        print(f'Fixed: {cls_name}')

print(f'\nTotal replacements: {replacements}')

# Verify a few lines
lines = content.split('\n')
print('\nVerification (lines 81-85):')
for i in range(80, 85):
    print(f'  {i+1}: {lines[i]}')

open('corepkg/runtime/_intent_handlers.py', 'w', encoding='utf-8').write(content)
print('\nDone')
