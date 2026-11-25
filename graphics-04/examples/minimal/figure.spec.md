title: Sheet-forming bench (EXAMPLE ONLY)
figure_id: figure01
mode: apparatus
## nodes
TUB | Steeping tub | vessel | @s2 "linen pulp from the steeping tub"
DEC | Deckle frame | device | @s2 "to the deckle frame"
MESH | Wire mesh | device | @s3 "rests on a wire mesh"
TRAY | Drip tray | waste | @s3 "into the drip tray"
FELT | Felt blanket | material | @s4 "onto a felt blanket"
PRESS | Screw press | device | @s5 "placed in the screw press"
GAUGE | Spring gauge | sensor | @s5 "A spring gauge on the screw press"
DIAL | Dial | output | @s5 "shows the force on a dial"
## edges
TUB -> DEC | pulp | material | @s2 "carries linen pulp from the steeping tub to the deckle frame"
DEC -> MESH | | depends | (I) @s3 "The deckle frame rests on a wire mesh" || support drawn as a dependency
MESH -> TRAY | drained water | waste | @s3 "drained water falls from the wire mesh into the drip tray"
MESH -> FELT | wet sheet | material | @s4 "The wet sheet is lifted from the wire mesh onto a felt blanket"
FELT -> PRESS | | material | @s5 "The felt blanket is placed in the screw press"
PRESS -> GAUGE | force | signal | @s5 "A spring gauge on the screw press shows the force"
GAUGE -> DIAL | reading | signal | @s5 "A spring gauge on the screw press shows the force on a dial"
## gaps
- Size of the wire mesh is not stated | kind=missing
## requirements
- required elements of the workorder => TUB,DEC,MESH,TRAY,FELT,PRESS,DIAL
