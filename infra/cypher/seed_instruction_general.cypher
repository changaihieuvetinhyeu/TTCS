MERGE (system:Entity {entity_key: 'clinic:system:a-care'})
SET system.name = 'Hệ thống A-Care',
    system.name_lc = 'hệ thống a-care',
    system.entity_type = 'clinic_system'

MERGE (patient:Entity {entity_key: 'clinic:role:patient'})
SET patient.name = 'Bệnh nhân',
    patient.name_lc = 'bệnh nhân',
    patient.entity_type = 'user_role'

MERGE (doctor:Entity {entity_key: 'clinic:role:doctor'})
SET doctor.name = 'Bác sĩ',
    doctor.name_lc = 'bác sĩ',
    doctor.entity_type = 'user_role'

MERGE (admin:Entity {entity_key: 'clinic:role:admin'})
SET admin.name = 'Quản trị viên',
    admin.name_lc = 'quản trị viên',
    admin.entity_type = 'user_role'

MERGE (guest:Entity {entity_key: 'clinic:role:guest'})
SET guest.name = 'Khách chưa đăng nhập',
    guest.name_lc = 'khách chưa đăng nhập',
    guest.entity_type = 'user_role'

MERGE (patientHome:Entity {entity_key: 'clinic:route:/patient/book'})
SET patientHome.name = '/patient/book',
    patientHome.name_lc = '/patient/book',
    patientHome.entity_type = 'route'

MERGE (doctorHome:Entity {entity_key: 'clinic:route:/doctor/schedule'})
SET doctorHome.name = '/doctor/schedule',
    doctorHome.name_lc = '/doctor/schedule',
    doctorHome.entity_type = 'route'

MERGE (adminHome:Entity {entity_key: 'clinic:route:/admin/dashboard'})
SET adminHome.name = '/admin/dashboard',
    adminHome.name_lc = '/admin/dashboard',
    adminHome.entity_type = 'route'

MERGE (patientCapability1:Entity {entity_key: 'clinic:capability:patient:book'})
SET patientCapability1.name = 'Đặt lịch khám',
    patientCapability1.name_lc = 'đặt lịch khám',
    patientCapability1.entity_type = 'capability'

MERGE (patientCapability2:Entity {entity_key: 'clinic:capability:patient:appointments'})
SET patientCapability2.name = 'Theo dõi lịch hẹn',
    patientCapability2.name_lc = 'theo dõi lịch hẹn',
    patientCapability2.entity_type = 'capability'

MERGE (patientCapability3:Entity {entity_key: 'clinic:capability:patient:history'})
SET patientCapability3.name = 'Xem lịch sử khám',
    patientCapability3.name_lc = 'xem lịch sử khám',
    patientCapability3.entity_type = 'capability'

MERGE (doctorCapability1:Entity {entity_key: 'clinic:capability:doctor:schedule'})
SET doctorCapability1.name = 'Xử lý lịch khám đang chờ',
    doctorCapability1.name_lc = 'xử lý lịch khám đang chờ',
    doctorCapability1.entity_type = 'capability'

MERGE (doctorCapability2:Entity {entity_key: 'clinic:capability:doctor:reports'})
SET doctorCapability2.name = 'Xem thống kê bác sĩ',
    doctorCapability2.name_lc = 'xem thống kê bác sĩ',
    doctorCapability2.entity_type = 'capability'

MERGE (doctorCapability3:Entity {entity_key: 'clinic:capability:doctor:finish'})
SET doctorCapability3.name = 'Cập nhật trạng thái khám xong hoặc hủy lịch',
    doctorCapability3.name_lc = 'cập nhật trạng thái khám xong hoặc hủy lịch',
    doctorCapability3.entity_type = 'capability'

MERGE (adminCapability1:Entity {entity_key: 'clinic:capability:admin:users'})
SET adminCapability1.name = 'Quản lý người dùng',
    adminCapability1.name_lc = 'quản lý người dùng',
    adminCapability1.entity_type = 'capability'

MERGE (adminCapability2:Entity {entity_key: 'clinic:capability:admin:services'})
SET adminCapability2.name = 'Quản lý dịch vụ',
    adminCapability2.name_lc = 'quản lý dịch vụ',
    adminCapability2.entity_type = 'capability'

MERGE (adminCapability3:Entity {entity_key: 'clinic:capability:admin:statistics'})
SET adminCapability3.name = 'Theo dõi số liệu tổng hợp hệ thống',
    adminCapability3.name_lc = 'theo dõi số liệu tổng hợp hệ thống',
    adminCapability3.entity_type = 'capability'

MERGE (guestCapability:Entity {entity_key: 'clinic:capability:guest:browse'})
SET guestCapability.name = 'Xem trang chủ, dịch vụ, đội ngũ bác sĩ, hướng dẫn, FAQ và liên hệ',
    guestCapability.name_lc = 'xem trang chủ, dịch vụ, đội ngũ bác sĩ, hướng dẫn, faq và liên hệ',
    guestCapability.entity_type = 'capability'

MERGE (system)-[r1:RELATION {relation_type: 'has_role'}]->(patient)
SET r1.display_relation = 'has role'
MERGE (system)-[r2:RELATION {relation_type: 'has_role'}]->(doctor)
SET r2.display_relation = 'has role'
MERGE (system)-[r3:RELATION {relation_type: 'has_role'}]->(admin)
SET r3.display_relation = 'has role'
MERGE (system)-[r4:RELATION {relation_type: 'has_role'}]->(guest)
SET r4.display_relation = 'has role'

MERGE (patient)-[r5:RELATION {relation_type: 'default_route'}]->(patientHome)
SET r5.display_relation = 'default route'
MERGE (doctor)-[r6:RELATION {relation_type: 'default_route'}]->(doctorHome)
SET r6.display_relation = 'default route'
MERGE (admin)-[r7:RELATION {relation_type: 'default_route'}]->(adminHome)
SET r7.display_relation = 'default route'

MERGE (patient)-[r8:RELATION {relation_type: 'can_access'}]->(patientCapability1)
SET r8.display_relation = 'can access'
MERGE (patient)-[r9:RELATION {relation_type: 'can_access'}]->(patientCapability2)
SET r9.display_relation = 'can access'
MERGE (patient)-[r10:RELATION {relation_type: 'can_access'}]->(patientCapability3)
SET r10.display_relation = 'can access'

MERGE (doctor)-[r11:RELATION {relation_type: 'can_access'}]->(doctorCapability1)
SET r11.display_relation = 'can access'
MERGE (doctor)-[r12:RELATION {relation_type: 'can_access'}]->(doctorCapability2)
SET r12.display_relation = 'can access'
MERGE (doctor)-[r13:RELATION {relation_type: 'can_access'}]->(doctorCapability3)
SET r13.display_relation = 'can access'

MERGE (admin)-[r14:RELATION {relation_type: 'can_manage'}]->(adminCapability1)
SET r14.display_relation = 'can manage'
MERGE (admin)-[r15:RELATION {relation_type: 'can_manage'}]->(adminCapability2)
SET r15.display_relation = 'can manage'
MERGE (admin)-[r16:RELATION {relation_type: 'can_manage'}]->(adminCapability3)
SET r16.display_relation = 'can manage'

MERGE (guest)-[r17:RELATION {relation_type: 'supports_guest_access'}]->(guestCapability)
SET r17.display_relation = 'supports guest access'

WITH 1 AS _
MATCH (e:Entity)
WHERE e.entity_key STARTS WITH 'clinic:'
SET e.source_system = 'manual',
    e.source_doc = 'Instruction.md'

WITH 1 AS _
MATCH (a:Entity)-[r:RELATION]->(b:Entity)
WHERE a.entity_key STARTS WITH 'clinic:' OR b.entity_key STARTS WITH 'clinic:'
SET r.source_system = 'manual',
    r.source_doc = 'Instruction.md'
