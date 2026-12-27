# rqt_graph as it is, but nobody can use a mouse here: it shows the topics as boxes and reads the graph every second.
from python_qt_binding.QtCore import QTimer
from python_qt_binding.QtGui import QIcon
from rqt_graph.main import main
from rqt_graph.ros_graph import RosGraph

init, restore, draw = RosGraph.__init__, RosGraph.restore_settings, RosGraph._redraw_graph_view


def start(self, context):
    QIcon.setThemeName("Tango")
    init(self, context)


def restore_settings(self, *arguments):
    restore(self, *arguments)
    self._widget.graph_type_combo_box.setCurrentIndex(1)  # Nodes/Topics (active)
    self._widget.namespace_cluster_spin_box.setValue(0)  # no frames, so that the graph is one line
    self.timer = QTimer()
    self.timer.timeout.connect(self._update_rosgraph)
    self.timer.start(1000)


def redraw(self):
    draw(self)
    edges = sorted(f"{edge.start.strip()} -> {edge.end.strip()}" for edge in self._graph.nt_edges)
    print("rqt_graph:", *(edge for edge in edges if "/can0" in edge), sep="\n  ", flush=True)


RosGraph.__init__, RosGraph.restore_settings, RosGraph._redraw_graph_view = start, restore_settings, redraw
main()
