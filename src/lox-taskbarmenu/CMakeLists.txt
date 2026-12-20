# Lox taskbar menu: Plasma's panel right-click menu + "Task Manager".
# Built in the Containerfile against the exact Plasma of the base image.
cmake_minimum_required(VERSION 3.22)
project(lox-taskbarmenu LANGUAGES CXX)

find_package(ECM 6.0 REQUIRED NO_MODULE)
set(CMAKE_MODULE_PATH ${ECM_MODULE_PATH})
include(KDEInstallDirs)
include(KDECMakeSettings)
include(KDECompilerSettings NO_POLICY_SCOPE)

find_package(Qt6 REQUIRED COMPONENTS Core Gui)
find_package(KF6 REQUIRED COMPONENTS CoreAddons I18n KIO Service)
find_package(Plasma REQUIRED)

add_definitions(-DTRANSLATION_DOMAIN=\"lox_taskbarmenu\")

kcoreaddons_add_plugin(lox_taskbarmenu SOURCES taskbarmenu.cpp INSTALL_NAMESPACE "plasma/containmentactions")
set_target_properties(lox_taskbarmenu PROPERTIES OUTPUT_NAME org.kde.lox.taskbarmenu)
target_link_libraries(lox_taskbarmenu Qt::Gui KF6::CoreAddons KF6::I18n KF6::KIOGui KF6::Service Plasma::Plasma)
