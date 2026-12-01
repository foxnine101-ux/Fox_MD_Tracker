# 製造武器のカード枠を、カードと読み違えないことの確認: python tools/test_forge.py
import sys,struct; sys.path.insert(0,__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__))))
import char_core as c
print(c.split_slots((255,3840,62409,179)))
print(c.split_slots((4001,0,0,0)), c.split_slots((254,4002,5,6)), c.split_slots((0,0,0,0)))
it={"cards":[{"id":255,"name":"ID255"},{"id":3840},{"id":62409},{"id":179}],"itemId":1,"wear":2}
print(c.fix_forge(it), it)
a=c.items_sig([{"wear":2,"itemId":1,"cards":[{"id":255},{"id":3840},{"id":62409},{"id":179}]}])
print(a==c.items_sig([it]))
assert c.split_slots((255,3840,62409,179))[0]==[] and c.split_slots((4001,0,0,0))[0]==[4001]
print("OK")
