"""One box, one frame: a box frame inside a larger box frame is left out (blue box, run 20261216_095122)."""

from cell_live.control.vision_v2 import one_frame_per_box


def _box(frame, conf=0.5, **more):
    return {"type": "box", "conf": conf, "box": list(frame), **more}


def test_the_frame_over_half_the_blue_box_is_left_out():
    whole = _box((2, 491, 209, 690), 0.69, edge=True)  # step picture testing/step_pictures/20261216_095157
    half = _box((112, 505, 208, 687), 0.52)
    lid = {"type": "lid", "conf": 0.93, "box": [203, 486, 412, 684]}
    candy = {"type": "candy", "conf": 0.77, "box": [119, 523, 195, 669]}
    assert one_frame_per_box([lid, whole, half, candy]) == [lid, whole, candy]


def test_two_boxes_side_by_side_are_both_kept():
    first, second = _box((0, 400, 200, 600)), _box((190, 400, 390, 600))
    assert one_frame_per_box([first, second]) == [first, second]


def test_things_inside_a_box_that_are_not_boxes_are_kept():
    box, candy, lid = _box((0, 400, 200, 600)), {"type": "candy", "box": [50, 450, 100, 550]}, {"type": "lid", "box": [10, 410, 190, 590]}
    assert one_frame_per_box([box, candy, lid]) == [box, candy, lid]


def test_two_equal_frames_are_both_kept_and_no_frame_is_needed():
    same, other = _box((0, 400, 200, 600), 0.6), _box((0, 400, 200, 600), 0.5)
    no_frame = {"type": "box", "conf": 0.4}
    assert one_frame_per_box([same, other, no_frame]) == [same, other, no_frame]
