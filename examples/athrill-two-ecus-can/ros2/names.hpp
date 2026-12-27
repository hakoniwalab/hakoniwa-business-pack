// The names of this example. A CAN frame does not tell who sent it: that 0x002 is the count of ECU 1 comes from the
// configuration of the ECUs (atk2-sc1/sample/HelloAutosarWithCom in hakoniwa-ecu-multiplay).
#pragma once

#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/u_int32.hpp>

using Count = std_msgs::msg::UInt32;

constexpr unsigned count_id = 0x002;
constexpr char count_topic[] = "/can0/ecu1/count";
constexpr char computer[] = "/raspi4";

inline rclcpp::QoS qos()
{
	return rclcpp::QoS(100).reliable();
}
