BirdTrace v1.0.0-test13 源码审查记录  
  
第 1 轮：启动流程、数据库初始化与备份机制  
  
一、审查基准  
  
* 项目：BirdTrace  
* 仓库：https://github.com/passant2000/birdtrace-win  
* 审查版本：v1.0.0-test13  
* 审查范围：  
    * 应用启动顺序  
    * SQLite 数据库初始化  
    * 旧数据库迁移入口  
    * 启动自动备份  
    * 手动备份  
    * 备份文件命名与保留策略  
* 审查方式：GitHub 实际源码静态检查。  
* 注意：本轮没有在 Windows 环境实际运行程序，也没有执行备份恢复测试。以下结论是源码审查结果，不代表运行测试结果。  
  
二、总体结论  
  
数据库采用 SQLite WAL 模式，备份使用 SQLite 原生 Connection.backup() API，这一点是正确的，避免了直接复制主数据库文件可能遗漏 WAL 中已提交数据的问题。  
  
目前发现两个需要处理的问题：  
  
* BT-DB-001：数据库初始化和数据清理发生在自动备份之前。  
* BT-DB-002：备份文件名只有分钟精度，同一分钟内多次备份会覆盖。  
  
另外，手动备份失败时缺少明确的用户提示，列为 P2。  
  
⸻  
  
三、问题清单  
  
BT-DB-001：启动迁移和数据清理发生在自动备份之前  
  
严重程度：P1  
  
涉及文件：  
  
* app/main.py  
* app/db.py  
  
源码：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/main.py#L156-L179  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L202-L217  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L373-L410  
  
实际执行顺序：  
  
1. main.py 创建 Library。  
2. Library.__init__() 执行 SCHEMA。  
3. 执行 _migrate()。  
4. _migrate() 内执行数据库结构升级及历史数据整理。  
5. main.py 随后更新鸟种数据。  
6. 最后才调用 lib.maybe_backup()。  
  
其中 _dedupe_records() 会删除符合其清理规则的重复记录。  
  
风险：  
  
如果数据库迁移或历史数据清理出现意外结果，自动备份已经发生在操作之后，无法直接恢复迁移前的数据库状态。  
  
尤其是涉及历史记录删除时，事后备份不能替代迁移前备份。  
  
建议：  
  
1. 在执行可能改变数据库结构或删除历史数据的迁移之前，先创建迁移前备份。  
2. 首次创建数据库时不必强制备份空库。  
3. 对已有数据库执行升级时，记录迁移前备份文件路径。  
4. 备份成功后才允许执行需要保护的迁移。  
5. 备份失败时，不应静默地继续执行可能造成不可逆数据变化的步骤。  
6. 保留现有增量迁移原则，不要通过重建数据库或删除旧表实现升级。  
  
需要开发智能体重点确认：  
  
* _migrate() 中所有 DDL、DML 是否具备一致的事务保护？  
* 如果迁移中途异常退出，下次启动能否安全续跑？  
* _dedupe_records() 的删除结果是否有迁移前备份保护？  
  
验证要求：  
  
* 构造一个已有数据的旧版本数据库。  
* 触发迁移前备份。  
* 模拟迁移中途异常。  
* 再次启动，检查数据库能否继续迁移。  
* 核对迁移前后的照片数、记录数、人工确认记录数。  
* 验证迁移前备份可以独立打开并读取。  
  
BT-DB-002：同一分钟内多次备份会覆盖同名文件  
  
严重程度：P2  
  
涉及文件：  
  
* app/db.py  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L3557-L3586  
  
当前命名方式：  
  
catalog-YYYYMMDD-HHMM.db  
  
代码使用：  
  
time.strftime("%Y%m%d-%H%M")  
  
因此文件名精确到分钟。  
  
风险：  
  
如果用户在同一分钟内连续执行两次强制备份，第二次备份会使用相同路径，覆盖第一次备份。  
  
这会使用户以为自己保存了两个不同时间点的恢复点，实际上只剩最后一次。  
  
建议：  
  
备份文件名至少精确到秒，或者使用唯一编号。  
  
例如：  
  
catalog-20261215-210635.db  
  
还可以在创建前检查目标路径是否存在，存在则生成新的唯一文件名。  
  
验证要求：  
  
* 同一分钟连续执行三次强制备份。  
* 检查是否生成三个不同文件。  
* 分别检查三个文件是否可以正常打开。  
* 确认旧备份不会被覆盖。  
  
BT-DB-003：手动备份失败没有明确提示  
  
严重程度：P2  
  
涉及文件：  
  
* app/db.py  
* app/ui/settings_page.py  
  
源码：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L3557-L3590  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/settings_page.py#L1159-L1167  
  
当前逻辑：  
  
maybe_backup() 捕获异常后打印 backup failed，并返回 None。  
  
设置页 _backup_now() 在返回值为真时才弹出成功提示；返回 None 时没有明确失败提示。  
  
风险：  
  
用户点击立即备份后，如果因为磁盘空间不足、文件权限或数据库异常而失败，界面不会明确告诉用户备份失败。  
  
对于数据安全功能，这种反馈不够可靠。  
  
建议：  
  
让备份函数返回明确的结果状态，区分：  
  
* 成功创建备份  
* 因 24 小时节流而未执行  
* 备份失败  
  
手动备份失败时显示具体原因，并保留原有备份，不要误报成功。  
  
自动备份失败可以继续保持不打扰用户的设计，但建议写入可查看的日志。  
  
验证要求：  
  
* 模拟备份目录无写入权限。  
* 模拟磁盘空间不足。  
* 确认界面明确提示失败。  
* 确认原有备份没有被删除。  
  
⸻  
  
四、本轮检查通过的部分  
  
1. SQLite WAL 备份方式正确  
  
maybe_backup() 使用：  
  
src.backup(dst_conn)  
  
而不是直接复制 catalog.db。  
  
这是正确的 SQLite 在线备份方式，对 WAL 模式更安全。  
  
建议保留，不要改成简单的 shutil.copy()。  
  
2. 自动备份具备基本节流  
  
默认 24 小时备份一次，避免每次启动都生成备份。  
  
3. 有备份保留策略  
  
默认保留最近 7 份，避免备份目录无限增长。  
  
4. 手动备份入口已经存在  
  
设置页有“立即备份”按钮，可以强制执行备份。  
  
5. 数据库连接采用线程本地方式  
  
Library.conn 使用 threading.local() 为不同线程分别创建 SQLite 连接，设置了 30 秒连接超时和 busy_timeout。  
  
这一设计符合当前多线程访问数据库的架构方向。  
  
⸻  
  
五、需要继续检查但本轮尚未下结论的事项  
  
以下内容留待后续轮次，不在本轮猜测：  
  
1. 数据库损坏时是否有检测、隔离和恢复机制。  
2. 是否存在完整的数据库备份恢复流程。  
3. WAL、SHM 文件在异常退出和恢复时的处理。  
4. 多线程连接是否都能正确结束。  
5. 应用退出时后台任务是否全部停止并完成必要的数据写入。  
6. Sidecar 镜像数据在异常退出后如何重新同步。  
7. 数据库迁移是否有完整、可重复执行的自动化验证。  
  
⸻  
  
六、交给开发智能体的处理要求  
  
请先审查并处理 BT-DB-001、BT-DB-002、BT-DB-003。  
  
要求：  
  
* 不要推翻现有 SQLite 架构。  
* 不要改变现有照片数据组织方式。  
* 不要把 Sidecar 改成数据库查询源。  
* 不要擅自新增或删除业务表。  
* 不要破坏已有数据库兼容性。  
* 修改前先备份。  
* 数据库迁移只允许增量、可恢复的方式。  
* 每项修改提供对应自动验证脚本。  
* 提交修改后提供实际改动文件、关键代码位置、验证脚本和执行结果。  
* 不要只回复“已修复”，必须提供可核对的证据。  
  
本轮状态：源码审查完成，问题待开发智能体处理。  
BirdTrace v1.0.0-test13 源码审查记录  
  
第 2 轮：数据库损坏恢复、异常退出与线程连接安全  
  
一、审查基准  
  
* 项目：BirdTrace  
* 仓库：https://github.com/passant2000/birdtrace-win  
* 审查版本：v1.0.0-test13  
* 本轮范围：  
    1. 数据库损坏检测与恢复  
    2. SQLite WAL 异常退出恢复  
    3. 数据库备份的可恢复性  
    4. Sidecar 异常退出后的状态一致性  
    5. 后台识别线程退出处理  
    6. 多线程 SQLite 连接配置  
  
审查方式：直接读取 GitHub 标签对应的实际源码，进行静态分析。  
  
注意：本轮没有在 Windows 上模拟断电、强制结束进程或实际制造数据库损坏。没有运行自动化测试。标注为源码确认的问题，是根据代码行为得出的结论，不代表已经完成故障注入验证。  
  
⸻  
  
二、总体结论  
  
本轮确认：  
  
* SQLite 使用 WAL 模式。  
* 自动备份使用 SQLite 原生 Backup API，而不是直接复制数据库文件。  
* Sidecar 正常运行时每 3 秒尝试写入，退出时也有一次 flush。  
* 但没有发现针对主数据库的完整损坏诊断和用户可操作的恢复流程。  
* 待同步的 Sidecar 目录集合只存在于内存中，异常退出后不能保证自动补写。  
* 多线程连接的外键约束配置存在值得优先处理的问题。  
* 应用退出时识别线程的停止处理不完整。  
  
本轮主要问题：  
  
编号	严重程度	问题  
BT-DB-004	P1	线程本地 SQLite 连接没有逐连接启用外键约束  
BT-DB-005	P1	缺少完整的数据库损坏检测与用户恢复流程  
BT-DB-006	P1	应用退出时没有停止并等待识别线程  
BT-DB-007	P2	Sidecar 待同步状态只存在内存，异常退出后可能丢失同步任务  
  
⸻  
  
三、问题详情  
  
BT-DB-004：线程本地 SQLite 连接没有逐连接启用外键约束  
  
严重程度：P1  
  
涉及文件：  
  
app/db.py  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L55-L60  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L202-L217  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L428-L440  
  
实际代码：  
  
数据库初始化的 SCHEMA 中包含：  
  
PRAGMA foreign_keys=ON;  
  
但是 Library.conn 创建新的线程本地连接时，只执行：  
  
* sqlite3.connect(self.db_path, timeout=30.0)  
* 设置 row_factory  
* PRAGMA busy_timeout=30000  
  
没有再次执行：  
  
PRAGMA foreign_keys=ON  
  
SQLite 的外键约束开关是连接级设置，不是整个数据库文件永久生效的设置。  
  
因此，初始化连接启用外键，不代表其他线程新建的连接也启用了外键。  
  
风险：  
  
导入、识别等后台线程通过各自连接写入数据库时，可能没有受到外键约束保护。  
  
例如，删除父记录后，子表数据是否自动级联删除，可能取决于执行操作的连接有没有启用外键。  
  
这可能造成孤立记录或数据清理行为不一致。  
  
建议：  
  
在 Library.conn 创建每个新连接时，统一执行：  
  
PRAGMA foreign_keys=ON  
  
并且不要只在初始化连接中配置。  
  
验证要求：  
  
1. 主线程和后台线程分别创建连接。  
2. 分别执行 PRAGMA foreign_keys。  
3. 确认每个连接都返回 1。  
4. 分别在两个连接上测试违反外键约束的写入。  
5. 验证删除父记录时的级联行为。  
6. 确认现有业务功能没有因启用约束而暴露历史孤立数据问题。  
  
注意：如果历史数据库已经存在孤立记录，应先检测并报告，不应直接删除数据。  
  
⸻  
  
BT-DB-005：缺少完整的数据库损坏检测与用户恢复流程  
  
严重程度：P1  
  
涉及文件：  
  
* app/db.py  
* app/main.py  
* app/ui/settings_page.py  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/main.py  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/settings_page.py  
  
实际检查结果：  
  
在本版本的数据库初始化、启动和设置页备份相关代码中，没有发现完整的：  
  
* PRAGMA integrity_check 检测流程。  
* PRAGMA quick_check 启动健康检查流程。  
* 数据库损坏后的隔离处理。  
* 从备份选择恢复的用户界面。  
* 恢复前自动保留当前数据库的机制。  
* 恢复后数据库完整性验证流程。  
  
目前发现的备份功能主要负责创建备份，没有发现配套的数据库恢复入口。  
  
风险：  
  
如果数据库损坏，普通用户可能不知道：  
  
* 数据库是否真的损坏。  
* 是否应该继续启动。  
* 哪个备份可以使用。  
* 如何恢复。  
* 恢复后照片目录与数据库记录是否仍然匹配。  
  
对照片管理软件来说，备份文件存在并不等于用户具备可用的恢复能力。  
  
重要区别：  
  
SQLite WAL 模式本身具有事务恢复能力。  
  
正常关闭或异常退出后，SQLite 会在重新打开数据库时处理 WAL 日志中的事务。  
  
因此，不能把所有异常退出都认定为数据库损坏。  
  
本问题关注的是：当 SQLite 自身无法正常打开数据库，或者完整性检查发现问题时，BirdTrace 是否能识别并引导用户安全恢复。  
  
建议：  
  
建立一个独立的数据库健康检查和恢复流程：  
  
1. 启动时识别数据库打开失败、结构异常和完整性异常。  
2. 区分普通 WAL 恢复、数据库损坏和文件访问权限问题。  
3. 发生异常时，不要自动覆盖原数据库。  
4. 先保留损坏数据库及其相关文件，方便用户排查。  
5. 提供备份列表和备份时间。  
6. 恢复前先备份当前数据库文件。  
7. 从选定备份恢复后执行完整性检查。  
8. 验证关键表和记录数量。  
9. 恢复失败时保留原始文件和备份，不进行破坏性清理。  
  
特别注意：  
  
数据库恢复不能只复制一个文件就结束。  
  
应考虑数据库连接是否全部关闭，以及 WAL/SHM 文件状态，避免旧连接继续操作被替换的数据库。  
  
恢复流程必须由 SQLite 安全地完成，不能在数据库仍被其他线程使用时直接覆盖。  
  
验证要求：  
  
* 正常数据库能够通过完整性检查。  
* 人为制造损坏的测试副本能够被识别。  
* 备份文件能够独立打开。  
* 恢复前后记录数量一致。  
* 人工确认记录、评分、鸟点和照片路径等关键字段保持一致。  
* 恢复失败时原始数据库仍然保留。  
* 恢复过程中断电或强制结束后，原始文件和备份仍可找回。  
  
⸻  
  
BT-DB-006：应用退出时没有停止并等待识别线程  
  
严重程度：P1  
  
涉及文件：  
  
* app/controller.py  
* app/core/worker.py  
* app/ui/main_window.py  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/controller.py#L364-L376  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/worker.py#L16-L42  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/main_window.py#L114-L120  
  
实际代码表现：  
  
AppController.stop_bg_workers() 在退出时处理：  
  
* 美学评分后台线程。  
* 连拍分组线程。  
* Sidecar flush。  
  
但是，控制器中还有一个识别线程：  
  
self.worker  
  
对应类为：  
  
RecognizeWorker(QThread)  
  
该类已经提供：  
  
stop()  
  
用于请求停止识别。  
  
但当前 stop_bg_workers() 中没有看到对 self.worker.stop() 和 self.worker.wait() 的调用。  
  
风险：  
  
如果用户正在识别大量照片时关闭程序，识别线程可能仍然处于运行状态。  
  
可能造成：  
  
* QThread 尚未结束，所属对象已经开始销毁。  
* Qt 线程销毁警告或异常退出。  
* 识别子进程没有得到正常结束机会。  
* 数据库连接仍被后台线程使用。  
* 退出过程不够可控。  
  
这里需要强调：SQLite 已提交事务通常不会因为进程退出而自动丢失，但后台线程没有完成退出收尾仍然是独立的稳定性问题。  
  
建议：  
  
退出时应统一处理所有后台线程：  
  
1. 请求识别线程停止。  
2. 等待识别线程完成当前安全收尾。  
3. 确保识别子进程退出。  
4. 等待其他数据库写入线程结束。  
5. 最后执行 Sidecar flush。  
6. 再允许应用完成退出。  
  
不要在没有确认线程已经结束时销毁其所属对象。  
  
验证要求：  
  
* 正在识别时关闭程序。  
* 识别任务能够收到停止请求。  
* 退出后没有仍在运行的识别子进程。  
* 不出现 QThread 销毁警告。  
* 重启后未完成识别的照片仍能进入待识别队列。  
* 已完成识别的记录不重复生成。  
  
⸻  
  
BT-DB-007：Sidecar 待同步状态只存在内存，异常退出后可能丢失同步任务  
  
严重程度：P2  
  
涉及文件：  
  
* app/db.py  
* app/controller.py  
* app/core/sidecar.py  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L2030-L2110  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/controller.py#L55-L65  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/controller.py#L352-L376  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/sidecar.py  
  
实际代码表现：  
  
Sidecar 的待同步目录记录在：  
  
self._sc_dirty  
  
它是内存中的集合。  
  
正常运行时：  
  
* 每 3 秒检查一次。  
* 识别或导入进行时暂缓写入。  
* 正常退出时再执行一次 flush_sidecars()。  
  
这套机制对正常退出有保护。  
  
但如果发生突然断电、系统崩溃或强制结束进程，内存中的 _sc_dirty 会消失。  
  
数据库已经提交的标注数据仍然可能存在，但 Sidecar 文件未必已经同步到最新状态。  
  
风险：  
  
由于 Sidecar 的设计目标之一是随照片文件夹迁移，在异常退出后，照片文件夹中的 Sidecar 可能落后于 SQLite 数据库。  
  
用户之后将照片目录复制到另一台电脑时，可能拿到旧版本标注数据。  
  
架构边界：  
  
本项目的 SQLite 是唯一工作存储和查询源。  
  
.birdtrace.json 是标注数据镜像与同步机制，不是查询源。  
  
因此，这不是要求改变现有数据库架构，而是需要保证镜像能够从数据库重新生成。  
  
建议：  
  
考虑增加可恢复的 Sidecar 同步机制：  
  
* 启动时能够识别需要重新同步的目录。  
* 或建立持久化的 Sidecar 待同步任务标记。  
* 对已经成功同步的目录清除待同步状态。  
* 写入失败继续保留待同步状态。  
* 不要因为启动时扫描失败就清除原有数据。  
* 不要让 Sidecar 反向覆盖本地已有人工编辑。  
  
建议优先评估启动时根据数据库状态进行安全重建的成本，再决定是否需要增加持久化队列。  
  
验证要求：  
  
1. 修改照片评分或鸟种确认。  
2. 在 Sidecar flush 之前强制结束程序。  
3. 重新启动。  
4. 检查是否能发现 Sidecar 落后。  
5. 确认 Sidecar 最终可以从数据库恢复到最新状态。  
6. 检查其他设备已有的未知条目没有被误删。  
7. 检查人工确认优先规则仍然有效。  
  
⸻  
  
四、本轮确认通过的设计  
  
1. SQLite WAL 模式  
  
源码：  
  
app/db.py  
  
数据库初始化包含：  
  
PRAGMA journal_mode=WAL  
  
这是合理的并发读写设计。  
  
正常情况下，SQLite 自身负责 WAL 事务恢复，不需要 BirdTrace 自行实现一套 WAL 解析器。  
  
2. SQLite Backup API  
  
源码：  
  
app/db.py 的 maybe_backup()  
  
使用：  
  
src.backup(dst_conn)  
  
而不是直接复制 catalog.db。  
  
这是正确的在线备份方式，应该保留。  
  
3. Sidecar 正常退出前 flush  
  
源码：  
  
app/controller.py  
  
正常退出时会尝试执行：  
  
self.win.lib.flush_sidecars()  
  
并且失败时，flush_sidecars() 会保留无法写出的目录标记。  
  
这一点是好的，不应为了简化代码而移除。  
  
4. 识别任务具备停止接口  
  
源码：  
  
app/core/worker.py  
  
RecognizeWorker 已经有 stop() 方法，说明线程具备协作式停止的基础。  
  
问题在于退出协调没有完整使用该接口。  
  
5. 识别任务可以在重启后重新进入待识别队列  
  
源码：  
  
app/core/worker.py  
  
识别工作通过 pending_photo_ids() 拉取任务，而不是只依赖内存中的任务列表。  
  
这为异常退出后的任务续跑提供了基础。  
  
但仍需通过实际测试确认中断时的边界状态。  
  
⸻  
  
五、交给开发智能体之前的注意事项  
  
本轮只记录问题，不要求立即修复。  
  
后续统一处理时，请特别注意：  
  
1. 不要把 WAL 正常恢复误判为数据库损坏。  
2. 不要在数据库连接仍然活动时直接替换数据库文件。  
3. 不要直接删除损坏数据库。  
4. 不要把 Sidecar 改成查询源。  
5. 不要破坏人工确认优先原则。  
6. 不要因为修复外键约束而擅自删除历史孤立记录。  
7. 不要为了退出线程而直接强制终止进程或线程。  
8. 不要在识别、导入仍有数据库写入时执行恢复。  
  
⸻  
  
六、本轮尚未完成的检查  
  
以下事项留待后续轮次：  
  
* 全部数据库写入方法是否有明确事务边界。  
* 多线程连接的提交和回滚是否一致。  
* 数据库锁竞争与长事务。  
* 导入、识别和 Sidecar 并发时的数据一致性。  
* 备份文件的实际恢复测试。  
* 照片文件与数据库记录不一致时的恢复策略。  
* 数据库迁移失败后的自动回滚。  
  
本轮状态：源码审查完成，问题待最终汇总，不进行修复。  
# BirdTrace v1.0.0-test13 源码审查记录 — 第 3 轮：照片导入、复制、移动、重复检测与数据库一致性  
## 一、审查基准  
* **项目：** passant2000/birdtrace-win  
* **审查版本：** v1.0.0-test13  
* **审查范围：** 照片扫描、路径去重、内容 Hash 去重、引用/复制/移动、照片入库、EXIF 写入、缩略图生成、Sidecar 回填、文件星级导入、RAW/JPG 配对、导入取消及结果统计。  
* **审查方式：** 阅读固定版本的实际源码，沿调用链检查文件系统操作与数据库操作的先后关系。  
* **本轮不做：** 不修改代码，不要求开发智能体立即修复，不把未经运行验证的推测写成确定故障。  
## 二、审查结论  
导入链已经具备比较完整的功能：  
* 支持引用、复制、移动三种模式。  
* 支持路径去重和内容 Hash 去重。  
* 支持分批查询 Hash，避免逐张查询数据库。  
* 支持取消导入，已完成的照片保留。  
* 支持 EXIF、GPS 鸟点、文件自带星级及 Sidecar 标注回填。  
* 支持 RAW/JPG 成对编目。  
但目前发现三个需要关注的问题：  
1. 移动/复制文件与数据库入库之间没有可靠的失败恢复机制。  
2. 单张照片入库后，后续步骤失败可能导致实际入库数量与导入结果统计不一致。  
3. RAW/JPG 配对函数扫描全库，而不是只扫描本批新导入照片，与代码注释描述不一致。  

  
⸻  

  
## 三、问题清单  
**BT-IMP-001 — P1：移动文件成功后，后续入库失败可能留下未编目的文件**  
**问题类型：** 源码确认的异常恢复风险。  
**源码位置：**  
* app/core/importer.py 第 135–159 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L135-L159  
* app/core/importer.py 第 176–180 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L176-L180  
**实际执行顺序：**  
1. 读取源文件 EXIF。  
2. 创建目标目录并确定目标文件名。  
3. move 模式调用 shutil.move()，copy 模式调用 shutil.copy2()。  
4. 获取目标文件大小、时间、Hash。  
5. 读取目标文件 EXIF。  
6. 调用 lib.add_photo() 写入数据库。  
7. 写入 EXIF、鸟点信息。  
8. 生成缩略图。  
9. 最后才把该照片加入 imported 列表，并增加 stats["added"]。  
整个过程由一个 try/except 包裹。任何中途异常都会进入 except，只增加 stats["failed"]。  
**实际风险：**  
* move 模式下，源文件可能已经被移动，但后续 EXIF 读取、数据库写入或缩略图生成失败。  
* 这种情况下，源位置已经没有原文件，而目标位置可能存在文件，但数据库未必有对应记录。  
* copy 模式下，目标文件可能已经复制成功，后续步骤失败时，目标目录会留下未编目的副本。  
这不是说每次移动都会出问题，而是当前代码没有为这种中途失败建立明确的补偿或恢复流程。  
**建议：**  
* 对 move 模式建立明确的失败恢复策略，不能仅依靠外围 except。  
* 对 copy 模式明确哪些失败需要清理未完成的目标副本，哪些情况应保留以便恢复。  
* 可以考虑为每张照片记录导入阶段或状态，使异常中断后能够识别未完成项目。  
* 不应为了实现回滚而误删用户原文件或已经成功入库的文件。  
**建议验证：**  
分别在以下阶段模拟异常：  
* 文件移动/复制之后、数据库写入之前。  
* add_photo() 之后、EXIF 写入之前。  
* EXIF 写入之后、缩略图生成期间。  
检查源文件、目标文件、数据库记录三者是否一致，以及重启后能否恢复。  

  
⸻  

  
**BT-IMP-002 — P1：照片已经入库，但后续步骤失败时，导入统计可能错误地报告失败**  
**问题类型：** 源码确认的统计一致性问题。  
**源码位置：**  
* app/core/importer.py 第 155–180 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L155-L180  
* app/db.py 第 507–513 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L507-L513  
* app/db.py 第 539–548 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L539-L548  
* app/core/importer.py 第 185–187 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L185-L187  
**实际执行顺序：**  
lib.add_photo() 内部立即执行 commit()。  
随后 lib.add_exif() 也单独执行 commit()。  
但导入器只有在后续鸟点处理、缩略图生成等步骤都成功后，才执行：  
* imported.append(...)  
* stats["added"] += 1  
* stats["new_ids"].append(pid)  
因此，如果照片已经写入数据库，但后面的缩略图生成等步骤抛出异常：  
* 数据库中已经存在照片记录。  
* stats["failed"] 会增加。  
* stats["added"] 不增加。  
* new_ids 不包含这张照片。  
* imported 不包含这张照片，因此后续 Sidecar 回填和脏标记流程也不会按正常路径处理它。  
此外，批次 count 最后取的是 stats["added"]，不一定等于数据库里实际属于该批次的照片数量。  
**用户可见影响：**  
用户可能看到“失败 1 张”，但照片实际上已经进入库中。  
下一次导入时，路径去重又可能将它识别为已经导入，从而跳过。用户容易误以为这张照片一直没有成功导入。  
**建议：**  
* 明确区分“数据库入库成功”和“导入后处理成功”。  
* added 应当反映真实入库结果，缩略图等附属步骤失败应有独立状态或错误统计。  
* 批次 count 应与数据库中实际入库记录保持一致。  
* Sidecar、星级、缩略图等后续步骤失败时，应保留可恢复状态，而不是让整张照片被统计为普通导入失败。  
**建议验证：**  
模拟 ensure_thumbnail() 抛出异常，检查：  
1. photos 表是否已有记录。  
2. stats["added"]、stats["failed"] 是否准确。  
3. batches.count 是否与批次实际照片数一致。  
4. new_ids 是否包含已入库照片。  
5. Sidecar 是否仍有机会在后续流程中补齐。  

  
⸻  

  
**BT-IMP-003 — P2：RAW/JPG 配对函数扫描全库，与“只处理本次导入”注释不一致**  
**问题类型：** 源码确认的范围不一致，可能产生历史数据副作用。  
**源码位置：**  
* app/core/importer.py 第 265–307 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L265-L307  
* 尤其是第 275–276 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L275-L276  
* 删除 RAW 独立照片记录的位置：第 293–300 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L293-L300  
**代码注释描述：**  
_merge_pairs() 的说明写明：  
* 只处理本次导入的新照片。  
* 历史库不受影响。  
* 已经挂载 RAW 的照片会跳过。  
**实际代码：**  
```
rows = lib.conn.execute(
    "SELECT id, path, file_hash FROM photos WHERE raw_path IS NULL"
).fetchall()
```
这里没有通过 batch_id 或本次导入的照片 ID 限定范围，而是查询全库所有 raw_path IS NULL 的照片。  
后续代码会根据同目录、同文件名主体，将 JPG 与 RAW 配对，并且：  
* 将 RAW 路径和 Hash 写入 JPG 主记录。  
* 删除 RAW 独立照片的识别记录。  
* 删除 RAW 独立照片的 EXIF。  
* 删除 RAW 独立照片的标签和作品集关联。  
* 删除 RAW 独立照片的 photos 行。  
**潜在影响：**  
如果用户以前已经分别导入过一张 JPG 和一张 RAW，之后再导入其他照片触发 _merge_pairs()，这两张历史照片也可能被自动配对。  
这与“历史库不受影响”的注释不符，而且配对过程中会删除 RAW 独立照片的数据库记录。  
这不一定意味着文件本身会被删除；当前代码删除的是数据库中的 RAW 独立编目记录，文件路径则挂到 JPG 主记录上。  
**建议：**  
* 明确配对范围到底是本批新导入照片，还是允许全库自动补配。  
* 如果产品决策是只处理本批，就应使用本批 ID 或批次 ID 限定范围。  
* 如果确实希望全库补配，应明确这是一次历史数据整理行为，不能继续在注释中声称历史库不受影响。  
* 对自动删除 RAW 独立记录的操作，应保证关联数据迁移和可恢复性。  
**建议验证：**  
1. 分别导入一张 JPG 和同名 RAW，使其成为两条独立记录。  
2. 再导入一张无关照片。  
3. 检查旧 JPG/RAW 是否被自动合并。  
4. 检查 RAW 原有的识别记录、标签、作品集关联是否按预期处理。  
5. 验证重复运行是否幂等。  

  
⸻  

  
**BT-IMP-004 — P2：导入失败只记录数量，不保留可供用户定位的失败原因**  
**问题类型：** 用户体验与故障诊断不足。  
**源码位置：**  
* app/core/importer.py 第 176–180 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L176-L180  
* app/ui/import_page.py 导入完成统计部分
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/import_page.py  
**实际代码：**  
普通异常被捕获后，只执行：  
```
stats["failed"] += 1
```
只有设置 BIRDTRACE_IMPORT_DEBUG 环境变量时，才会打印完整 traceback。  
导入完成界面主要显示新增、跳过重复和失败数量，没有看到逐张失败文件名及具体原因的结果列表。  
**用户可见影响：**  
用户只知道有几张失败，却不知道：  
* 哪张照片失败。  
* 是文件无法读取、目标目录不可写、文件被占用，还是数据库写入失败。  
* 是否已经复制或移动成功。  
* 是否已经在数据库中留下记录。  
对于大型图库，这会增加定位和恢复成本。  
**建议：**  
* 保存失败文件路径、失败阶段、异常类型和简短原因。  
* 区分“未入库”“已入库但后处理失败”“文件操作失败”。  
* 导入完成后允许查看失败明细。  
* 不要向普通用户直接展示冗长 traceback，但应保留日志供排查。  
**建议验证：**  
分别模拟文件读取失败、目标目录不可写、缩略图生成失败、数据库写入失败，检查失败明细是否能准确指出文件和阶段。  

  
⸻  

  
## 四、已检查且表现合理的部分  
以下是本轮实际读到的实现，不代表所有边界情况都已运行验证。  
**1. 路径去重和内容 Hash 去重**  
源码位置：  
* app/core/importer.py 第 101–127 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L101-L127  
* app/db.py 第 497–505 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L497-L505  
已看到：  
* 先通过绝对路径排除已经入库的文件。  
* 再通过文件 Hash 检查内容重复。  
* Hash 查询按批次执行。  
* Hash 读取失败时没有直接认定重复，而是尝试继续处理。  
这是合理的两层去重结构。  
**2. 复制时保留文件元数据**  
源码位置：  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L139-L149  
copy 模式使用 shutil.copy2()，而不是普通 copy()，能够保留常见文件元数据。  
**3. 按拍摄年月组织目标目录**  
源码位置：  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L62-L73  
优先使用 EXIF 拍摄时间组织目录，缺少拍摄时间时使用当前年月；目标文件名冲突时自动添加序号，没有直接覆盖已有文件。  
**4. 取消导入的基本语义清晰**  
源码位置：  
* app/core/importer.py 第 129–134 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L129-L134  
* app/ui/import_page.py 中 ImportThread 的 request_stop() 和 run() 实现。  
取消操作在每张照片处理前检查，已完成的照片保留，不是强行中断当前文件操作。这种设计符合批量导入的基本预期。  
**5. Sidecar 回填遵循已有编辑优先原则**  
源码位置：  
* app/core/importer.py 第 188–215 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L188-L215  
* app/core/sidecar.py 第 148–250 行
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/sidecar.py  
从代码看，导入时会按 Hash 从源目录读取 Sidecar，并且对本地已有人工编辑的记录保持保护；评分等字段也采用本地已有值优先的策略。  
这一设计与 BirdTrace 既定的 SQLite 工作存储、Sidecar 跨机器镜像机制一致。本轮没有发现需要改变这一架构的理由。  
**6. 文件自带星级不会覆盖 BirdTrace 已有评分**  
源码位置：  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/importer.py#L248-L261  
apply_file_ratings() 只更新当前评分为 0 的非视频照片，并且将星级限制在 0–5 范围。符合人工评分优先原则。  

  
⸻  

  
## 五、本轮未检查或未完成验证的内容  
以下事项不能因为本轮没有发现问题，就视为已经通过：  
1. 不同磁盘之间 shutil.move() 的中断恢复行为。  
2. Windows 文件占用、权限变化、网络盘断开时的真实表现。  
3. 同一批次中多个不同路径但内容相同的文件，在异常发生后的完整去重行为。  
4. 复制/移动过程中断电后的文件完整性。  
5. RAW/JPG 配对在各种扩展名大小写、同名多 RAW 格式情况下的完整行为。  
6. 导入线程与识别线程并行时，数据库连接和照片文件的竞争情况。  
7. Windows 便携版实际运行验证。  
本轮只做了源码检查，没有声称执行过上述测试。  

  
⸻  

  
## 六、交给开发智能体的处理原则  
本轮暂不要求修复。等全部审查轮次结束后，再统一制定修复方案。  
建议开发智能体在设计修复方案时遵守：  
1. 不改变 BirdTrace 的 SQLite 唯一工作存储原则。  
2. 不让 Sidecar 参与数据库查询。  
3. 不擅自改变 RAW 的产品定位。  
4. 不为了修复导入一致性而引入复杂、庞大的新架构。  
5. 任何文件移动、复制与数据库写入的协调机制，都必须考虑中断、重启和可恢复性。  
6. 任何可能删除数据库记录的 RAW/JPG 配对行为，都必须明确范围和恢复策略。  
7. 每个修复点配备独立自动验证脚本。  
**本轮最终记录：**  
* BT-IMP-001：P1  
* BT-IMP-002：P1  
* BT-IMP-003：P2  
* BT-IMP-004：P2  
**本轮总体判断：** 导入功能覆盖面较完整，基本流程清晰；主要隐患集中在文件系统操作与数据库提交之间缺乏统一的失败恢复边界，以及导入统计不能始终代表真实入库结果。建议将这部分列入 1.0 稳定性修复重点。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 4 轮：照片删除、移除、路径修复与文件丢失检测  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： 照片移除、隔离区恢复、数据库关联清理、文件丢失检测、重新链接、增量扫描重链接。  
审查方式： 实际读取固定版本 GitHub 源码，静态分析调用链。未在 Windows 环境运行应用或执行验证脚本。  
  
⸻  
  
一、本轮发现的问题  
  
BT-FS-001：照片曾进入隔离区并恢复后，再执行「从鸟迹移除」可能触发外键约束错误  
  
优先级：P1  
  
问题性质：源码可确认的条件性问题。  
  
1. 涉及源码  
  
* app/db.py：隔离区表建表，约第 317–325 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L317-L325  
* app/db.py：隔离区恢复，约第 1144–1193 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L1144-L1193  
* app/db.py：照片移除，约第 1336–1364 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L1336-L1364  
* app/ui/timeline/select_bar.py：批量移除调用，约第 570–594 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/select_bar.py#L570-L594  
* app/ui/viewer.py：查看器移除调用，约第 944–968 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/viewer.py#L944-L968  
  
2. 代码行为  
  
隔离区表的定义中：  
  
* quarantine.photo_id 引用 photos.id。  
* 外键没有设置 ON DELETE CASCADE。  
  
照片恢复时，quarantine_restore() 并没有删除隔离历史记录，而是将其 restored_at 更新为恢复时间。  
  
但是 remove_photo() 删除照片时，显式清理的关联表只有：  
  
* records  
* exif  
* photo_tags  
* collection_photos  
  
没有清理 quarantine 表中的历史记录。  
  
因此，照片只要曾经进入隔离区并成功恢复，隔离表中就可能仍然保留指向该照片的历史记录。  
  
在外键约束启用的连接上，后续执行：  
  
DELETE FROM photos WHERE id=?  
  
就可能因为仍存在 quarantine.photo_id 引用而触发 SQLite FOREIGN KEY constraint failed。  
  
3. 用户影响  
  
* 用户可能无法移除曾经隔离并恢复过的照片。  
* 时间线和查看器的移除按钮都可能遇到这个问题。  
* 如果异常没有在界面层妥善处理，用户可能看到操作失败，甚至遇到未处理异常。  
* 这类问题不一定在普通照片上出现，因此日常使用未必容易发现。  
  
4. 修复建议  
  
请开发智能体先确认隔离历史的产品语义，再决定处理方式：  
  
1. 删除照片前，妥善处理其 quarantine 历史记录。  
2. 如果需要保留隔离历史，应考虑让历史记录不再以阻止删除照片的方式引用 photos。  
3. 如果决定删除关联历史，则应在同一数据库事务中完成。  
4. 不要为了绕过错误而关闭外键约束。  
5. 同时检查其他引用 photos.id 的表，确保照片移除时没有遗漏。  
  
5. 建议验证方法  
  
编写独立验证脚本：  
  
1. 创建一张测试照片并导入。  
2. 将照片移入隔离区。  
3. 恢复照片。  
4. 确认 quarantine 中仍有该照片的历史记录。  
5. 执行 remove_photo(photo_id)。  
6. 检查是否出现外键异常。  
7. 检查照片及关联数据是否按预期清理。  
8. 再测试一张从未进入隔离区的照片，确认普通移除流程不受影响。  
  
审查结论： 这是明确的关联数据生命周期问题，建议优先修复。  
  
⸻  
  
BT-FS-002：增量扫描的单张重链接没有同步标记 Sidecar，也没有主动失效文件状态缓存  
  
优先级：P2  
  
问题性质：源码可确认的实现不一致。  
  
1. 涉及源码  
  
* app/db.py：relink_one()，约第 3101–3115 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L3101-L3115  
* app/db.py：relink_photos()，约第 2103–2159 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L2103-L2159  
* app/db.py：Sidecar 脏目录标记机制，约第 2037–2090 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L2037-L2090  
* app/ui/import_page.py：增量扫描确认重链接，约第 480–512 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/import_page.py#L480-L512  
  
2. 代码行为  
  
目前存在两条重链接路径：  
  
路径 A：时间线手动重新链接  
  
调用 relink_photos()。  
  
该方法在更新照片路径后：  
  
* 调用 _sidecar_touch(paths=[str(target)])。  
* 提交数据库。  
* 调用 invalidate_file_status()。  
  
路径 B：导入页增量扫描重链接  
  
用户确认扫描结果后，调用 relink_one()。  
  
该方法：  
  
* 校验传入的预期 Hash 与数据库 Hash 是否一致。  
* 更新 photos.path。  
* 将 missing 设置为 0。  
* 提交数据库。  
  
但没有执行：  
  
* _sidecar_touch(paths=[new_path])  
* invalidate_file_status()  
  
两条重链接路径的维护行为不一致。  
  
3. 用户影响  
  
Sidecar 方面：  
  
如果照片从原文件夹移动到新文件夹，增量扫描成功重链接后，数据库路径已经改变，但新文件夹不会因为这次操作而被主动标记为 Sidecar 待同步目录。  
  
这可能导致新文件夹没有及时获得 .birdtrace.json 标注镜像。  
  
这与 BirdTrace 现有的 DB + Sidecar 设计目标不完全一致。  
  
文件状态缓存方面：  
  
如果此前文件状态缓存仍记录该照片为丢失，增量重链接成功后，缓存可能暂时保留旧状态。  
  
虽然缓存有有效期，但在缓存失效前，时间线等界面可能短暂显示旧的丢失状态。  
  
4. 修复建议  
  
建议统一两条重链接路径的后置处理：  
  
1. 数据库路径更新成功后，标记新目录 Sidecar 为脏。  
2. 主动失效文件状态缓存，并确保旧扫描快照不能覆盖新状态。  
3. 只有数据库更新成功后才执行后续状态刷新。  
4. 不改变现有 Hash 校验机制。  
5. 不让 Sidecar 参与查询，SQLite 仍然是唯一工作存储和查询源。  
  
5. 建议验证方法  
  
编写增量扫描重链接专项脚本：  
  
1. 导入一张照片。  
2. 将原文件移动到另一个目录。  
3. 通过增量扫描发现该照片。  
4. 确认用户选择重链接。  
5. 检查数据库路径及 missing 状态。  
6. 检查新目录是否进入 Sidecar 脏目录队列。  
7. 执行 Sidecar flush，检查新目录是否生成或更新 .birdtrace.json。  
8. 检查文件状态缓存是否及时更新。  
9. 再验证时间线手动重链接路径，确认两条路径行为一致。  
  
审查结论： 不是 Hash 匹配算法的问题，而是重链接成功后的配套状态维护不一致。  
  
⸻  
  
二、本轮通过项与值得保留的设计  
  
1. 照片移除与物理文件分离  
  
remove_photo() 的设计明确：  
  
* 删除数据库编目记录。  
* 清理缩略图缓存。  
* 不移动、不删除原始照片文件。  
  
时间线和查看器的确认提示也明确告诉用户这一点。  
  
这符合 BirdTrace 作为成品照片管理软件的定位，应保留。  
  
2. 离线与真正丢失分开处理  
  
app/core/offline.py 将原图状态分为：  
  
* OK：文件可用。  
* OFFLINE：所在磁盘或网络卷未接入。  
* MISSING：所在卷可用，但文件不在原路径。  
  
这种区分很重要，避免用户只是拔掉移动硬盘，就被软件误导为照片丢失。  
  
3. 文件丢失检测有后台扫描和代际保护  
  
时间线使用后台扫描，并通过 _fs_gen 处理扫描期间发生的状态变化。  
  
旧扫描结果不会直接覆盖较新的重链接状态。  
  
这套设计值得保留。  
  
4. 手动重新链接有内容校验  
  
relink_photos() 优先通过文件名、Hash、文件大小等信息匹配，且对唯一同名候选保留了兼容性处理。  
  
tools/verify_offline.py 也包含：  
  
* 同名但内容不同的文件不应优先误配。  
* 改名文件通过 Hash 找回。  
* 离线磁盘上的照片不应被当成普通丢失照片。  
* 唯一同名候选允许兼容重新保存过的文件。  
  
这些测试覆盖了重要场景。  
  
5. 增量扫描坚持人工确认  
  
scan_increment() 只生成候选清单，不擅自修改数据库、移动或删除照片。  
  
新增、疑似移动/改名、内容变化分别处理，且内容变化不会自动覆盖原记录。  
  
这一原则应保留。  
  
⸻  
  
三、本轮审查结论  
  
编号	优先级	问题	状态  
BT-FS-001	P1	隔离恢复后的历史记录可能阻止照片移除	源码确认，待运行验证  
BT-FS-002	P2	增量扫描重链接缺少 Sidecar 标记和缓存失效	源码确认，待运行验证  
  
本轮没有修改任何源码，也没有要求开发智能体提前修复。  
  
静态源码审查不能代替 Windows 实机验证；以上问题应在后续修复方案审查和专项验证中闭环。  
  
⸻  
  
四、下一轮建议  
  
第 5 轮：照片查看器、缩略图缓存、原图读取、视频播放与媒体文件异常处理。  
  
重点审查：  
  
1. 缩略图生成、缓存命名和失效策略。  
2. 原图损坏、格式不支持、权限不足时的界面表现。  
3. 图片旋转、方向信息和 EXIF 显示一致性。  
4. 视频抽帧、播放与缺失文件处理。  
5. RAW 附属文件与主照片的关联生命周期。  
6. 大图查看、切换照片时的资源释放与异常处理。  
  
本轮编号到 BT-FS-002 为止。下一轮继续使用新的问题编号前缀，避免与本轮混淆。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 5 轮：查看器、缩略图缓存、原图读取与视频播放  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： 大图查看器、图片解码、缩略图生成与缓存、EXIF 方向处理、视频播放和抽帧。  
审查方式： 实际读取固定版本源码及相关验证脚本，静态检查调用链。未在 Windows 实机执行本轮验证。  
  
⸻  
  
一、本轮发现的问题  
  
BT-MED-001：原图文件存在但无法解码时，查看器没有明确的失败提示  
  
优先级：P2  
  
问题性质：源码可确认的异常处理缺口。  
  
1. 涉及源码  
  
* app/ui/viewer.py：ZoomableView.set_image()，第 53–59 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/viewer.py#L53-L59  
* app/ui/viewer.py：PhotoViewer._load()，第 513–547 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/viewer.py#L513-L547  
  
2. 代码行为  
  
查看器目前先通过：  
  
Path(photo["path"]).exists()  
  
判断文件是否存在。  
  
如果文件不存在，会显示明确的离线或丢失提示，这部分设计合理。  
  
但如果文件存在、只是文件内容损坏或 Qt 无法解码：  
  
1. _load() 会进入文件存在分支。  
2. 调用 self.view.set_image(photo["path"])。  
3. set_image() 创建 QPixmap(path)。  
4. 没有检查 pm.isNull()。  
5. 无论图片是否成功加载，都会设置场景矩形并继续显示。  
  
因此，文件存在但无法解码时，界面可能只显示空白查看区域，而不是告诉用户原图无法读取。  
  
这与已经实现的离线文件提示体验不一致。  
  
3. 用户影响  
  
可能遇到的情况：  
  
* 照片文件损坏。  
* 文件扩展名与实际格式不一致。  
* 图片解码器无法处理该文件。  
* 文件权限或读取过程发生异常。  
  
用户无法直接判断是照片损坏、格式问题还是查看器故障。  
  
4. 修复建议  
  
建议：  
  
1. QPixmap 加载后检查 isNull()。  
2. 加载失败时显示明确的占位提示。  
3. 提示中区分文件不存在与文件存在但无法解码。  
4. 保留照片数据库记录、识别记录和人工标注，不要因为预览失败而自动删除数据。  
5. 允许用户继续切换照片，不能让单张坏图影响整个查看器。  
  
5. 建议验证方法  
  
制作以下测试样本：  
  
* 正常 JPG。  
* 文件存在但内容损坏的 JPG。  
* 扩展名为 JPG、实际内容不是图片的文件。  
* 无权限读取的图片文件。  
  
逐一打开查看器，确认：  
  
* 正常图片显示正常。  
* 无法解码时有明确提示。  
* 左右切换仍然正常。  
* 识别记录和人工标注不受影响。  
* 关闭查看器不产生异常。  
  
⸻  
  
BT-MED-002：缩略图缓存文件损坏时，不保证自动重新生成  
  
优先级：P2  
  
问题性质：源码可确认的缓存容错不足。  
  
1. 涉及源码  
  
* app/media.py：cached_thumbnail()，第 30–34 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/media.py#L30-L34  
* app/media.py：_cached_usable()，第 37–56 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/media.py#L37-L56  
* app/media.py：ensure_thumbnail()，第 68–110 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/media.py#L68-L110  
  
2. 代码行为  
  
缩略图缓存有两条需要关注的路径。  
  
情况 A：目标尺寸缓存已经存在，但文件损坏  
  
ensure_thumbnail() 首先执行：  
  
if tp.exists(): return tp  
  
它只检查文件是否存在，不验证文件能否被 Pillow 正常解码。  
  
因此，损坏的目标尺寸缓存仍会被直接返回，不会重新生成。  
  
情况 B：目标尺寸缓存不存在，但更大尺寸缓存损坏  
  
程序会通过 _cached_usable() 找到一张尺寸足够大的缓存图，尝试打开并降采样。  
  
如果这张缓存图损坏，异常会进入 ensure_thumbnail() 外层的异常处理，直接返回 None。  
  
此时没有继续尝试从原始照片重新解码生成缩略图。  
  
3. 用户影响  
  
例如：  
  
* 某张照片的 512px 缩略图正常，但 256px 缩略图损坏。  
* 某次异常退出或旧版本遗留了不可读的 WebP 缓存。  
* 用户清理缓存时留下了不完整文件。  
  
这些情况下，即使原始照片完好，缩略图也可能无法自动恢复。  
  
对大量照片管理软件来说，缓存本应是可丢弃、可重建的数据。缓存损坏不应该长期影响照片展示。  
  
4. 修复建议  
  
建议增强缓存自愈机制：  
  
1. 目标尺寸缓存存在时，必要时验证其可读性。  
2. 缓存打不开时，将其视为无效缓存。  
3. 更大尺寸缓存损坏时，继续尝试其他可用缓存。  
4. 所有缓存都不可用时，回退到原始照片重新生成。  
5. 新缓存继续采用现有临时文件加原子替换机制。  
6. 不要因为缩略图生成失败而修改数据库中的照片记录。  
  
不需要因此改变当前缓存目录结构或整体缩略图架构。  
  
5. 建议验证方法  
  
编写独立缓存恢复脚本：  
  
1. 导入一张正常图片。  
2. 生成 512px 缩略图。  
3. 人为破坏 512px 缩略图。  
4. 请求生成 256px 缩略图。  
5. 检查是否能从原图恢复。  
6. 再生成一张正常 256px 缓存。  
7. 人为破坏 256px 缓存。  
8. 再次调用 ensure_thumbnail()。  
9. 检查是否自动重新生成有效 WebP。  
10. 用 Pillow 重新打开生成的缓存，确认可以正常解码。  
  
审查结论： 缓存生成时已经使用原子替换，这一点值得保留；问题在于读取和缓存失效时缺少完整的自愈流程。  
  
⸻  
  
二、本轮通过项与值得保留的设计  
  
1. 查看器的缩放和自适应体验  
  
ZoomableView 已实现：  
  
* 首次打开自动适配视口。  
* 窗口调整大小时自动重新适配。  
* 鼠标滚轮缩放。  
* 拖动平移。  
* 双击恢复自适应。  
* 手动缩放后不抢夺用户当前视角。  
  
tools/verify_viewer.py 对窗口尺寸变化、缩放和视口覆盖率有专门断言。  
  
这套交互设计值得保留。  
  
2. 查看器处理离线原图的方式  
  
PhotoViewer._load() 能区分：  
  
* 原图所在磁盘离线。  
* 原图在原位置不存在。  
  
而且会明确告诉用户缩略图、标注、统计和分享卡文字不受影响。  
  
这与 BirdTrace 的引用式照片管理设计一致。  
  
3. 缩略图生成采用较大的已有缓存作为降采样源  
  
ensure_thumbnail() 优先尝试利用更大尺寸缓存，避免每个页面都重新解码高像素原图。  
  
对于大量照片的时间线、鸟种页面和作品集，这是一项合理的优化。  
  
4. 缩略图写入采用原子替换  
  
_save_thumb() 使用唯一临时文件，再通过 os.replace() 替换目标缓存。  
  
这是针对多个线程可能同时生成同一缩略图的正确防护方向，应保留。  
  
5. EXIF 方向处理  
  
media.ensure_thumbnail() 使用 ImageOps.exif_transpose()，生成缩略图时会处理 EXIF 方向信息。  
  
这能避免大量手机照片因方向标记而出现缩略图旋转错误。  
  
本轮没有确认查看器直接使用 QPixmap 时是否在所有 Windows 环境下都能一致处理 EXIF 方向，因此不将其列为已确认缺陷，建议后续专项实测。  
  
6. 视频归档与播放  
  
检查了：  
  
* app/core/video.py  
* app/ui/viewer.py  
* app/controller.py  
* tools/verify_video.py  
  
已实现：  
  
* MP4、MOV、AVI、MKV 类型判定。  
* Qt Multimedia 视频时长探测。  
* 首帧及指定时间点抽帧。  
* 查看器内嵌视频播放。  
* 播放进度与时间显示。  
* 关闭查看器时停止播放。  
* 视频缩略图进入统一的缩略图缓存目录。  
* 视频不进入普通照片自动识别池。  
* 未能探测时长的视频通过会话内 _vid_done 避免无限重复处理。  
  
tools/verify_video.py 对控制器视频处理链有较完整的测试，并在环境具备 imageio_ffmpeg 时尝试生成真实 MP4 做解码验证。  
  
验证范围限制： 测试脚本明确说明，视频抽帧喂入识别管线不在其验证范围内；真实视频解码部分在缺少 imageio_ffmpeg 时会跳过。查看器真实播放也留给实机验证。因此不能把该脚本视为已经覆盖所有视频播放和识别场景。  
  
⸻  
  
三、本轮审查结论  
  
编号	优先级	问题	状态  
BT-MED-001	P2	原图存在但无法解码时缺少明确提示	源码确认，待运行验证  
BT-MED-002	P2	缩略图缓存损坏时缺少完整自愈机制	源码确认，待运行验证  
  
本轮没有修改源码，也没有要求开发智能体提前修复。  
  
⸻  
  
四、下一轮建议  
  
第 6 轮：照片元数据、EXIF、GPS、时间信息、评分同步与 RAW/JPG 关联。  
  
重点审查：  
  
1. EXIF 读取失败时是否影响照片导入。  
2. GPS 坐标、拍摄时间和时区处理。  
3. EXIF 方向与图像实际显示方向的一致性。  
4. JPEG、PNG、TIFF、WebP、HEIC 等格式的元数据兼容。  
5. 文件自带星级与数据库人工评分的优先级。  
6. RAW/JPG 配对、关联、重新导入和移除时的数据一致性。  
7. .birdtrace.json 与元数据字段的同步边界。  
  
继续遵循现有架构：SQLite 是唯一工作存储和查询源，Sidecar 是随照片目录迁移的标注镜像与恢复机制，不把 Sidecar 改造成查询源。  
  
第 5 轮结束。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 6 轮：EXIF、GPS、拍摄时间、评分同步与 RAW/JPG 关联  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： EXIF 读取、GPS 坐标、拍摄时间、文件自带星级、星级写回、Sidecar 评分同步、RAW/JPG 配对。  
审查方式： 实际读取固定版本源码和相关验证脚本，静态检查数据流及优先级。未在 Windows 实机运行本轮验证。  
  
⸻  
  
一、本轮发现的问题  
  
BT-META-001：XMP 明确标记为无星级或拒绝旗标时，仍可能回退读取 EXIF 中的旧星级  
  
优先级：P2  
  
问题性质：源码确认的条件性优先级问题，具体用户影响待实测。  
  
1. 涉及源码  
  
* app/exif.py：_to_rating()，第 56–63 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/exif.py#L56-L63  
* app/exif.py：_rating_from_sources()，第 105–119 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/exif.py#L105-L119  
* app/exif.py：read_rating()，第 122–144 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/exif.py#L122-L144  
* tools/verify_file_rating.py：星级优先级测试  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/tools/verify_file_rating.py  
  
2. 代码行为  
  
当前读取优先级是：  
  
1. XMP xmp:Rating  
2. EXIF IFD0 0x4746  
3. XMP xmp:RatingPercent  
  
但 _rating_from_sources() 目前是先把字段转换成 1～5 星。  
  
如果 XMP 中存在 xmp:Rating=-1，_to_rating() 会返回 0；随后程序把它当成没有可用星级，继续读取 EXIF。  
  
同样，XMP xmp:Rating=0 也会进入这个回退路径。  
  
因此，以下情况可能发生：  
  
文件中的字段	当前结果  
XMP=4，EXIF=3	4  
XMP=-1，EXIF=5	5  
XMP=0，EXIF=5	5  
XMP 不存在，EXIF=5	5  
  
前两种正常星级冲突的优先级已有测试，但后两种明确无星级值与旧 EXIF 星级冲突的情况没有覆盖。  
  
3. 用户影响  
  
如果某些软件更新了 XMP 星级，却没有同步清理文件中遗留的 EXIF Rating：  
  
* 用户可能以为照片已经清除星级或标记为拒绝片。  
* BirdTrace 导入时却可能读出旧 EXIF 星级。  
* 旧星级进入 SQLite 后，会影响照片排序和精选结果。  
  
需要强调：这里不是说所有 Lightroom 文件都会发生问题，而是指出当前读取逻辑在两个字段冲突时存在回退歧义。  
  
4. 修复建议  
  
建议先明确产品所采用的文件星级语义：  
  
1. 如果 XMP xmp:Rating 明确存在，是否应该无条件优先于 EXIF，即使其值为 0 或 -1？  
2. XMP 字段不存在时，才是否回退到 EXIF？  
3. RatingPercent 应当在 XMP Rating 不存在时使用，还是在其无效时使用？  
4. 不同软件写入的 0、-1 和字段缺失应当分别定义。  
  
不要直接把所有 0 和 -1 混成一个含义。  
  
5. 建议验证方法  
  
扩展 tools/verify_file_rating.py，增加以下合成 JPEG：  
  
* XMP Rating=-1，EXIF Rating=5。  
* XMP Rating=0，EXIF Rating=5。  
* XMP Rating=5，EXIF Rating=0。  
* XMP Rating 缺失，EXIF Rating=5。  
* XMP Rating 乱码，EXIF Rating=5。  
* 只有 RatingPercent，没有 Rating。  
  
同时在 Windows 资源管理器中检查对应文件的实际分级显示，明确 BirdTrace 的读取结果是否与用户看到的文件分级一致。  
  
审查结论： 这是一个边界数据冲突问题，不影响普通单一星级文件的读取，但建议在 1.0 正式版前明确规则并补充测试。  
  
⸻  
  
二、本轮通过项与值得保留的设计  
  
1. EXIF 读取异常不会轻易阻断整个导入链  
  
read_exif() 对异常进行了捕获，能够返回已有字段及错误信息，而不是让所有 EXIF 异常直接向外抛出。  
  
导入流程对普通图片还设置了尺寸读取回退。  
  
需要注意：严重损坏、无法解码的图片仍可能导入失败，这是合理的边界，不应要求软件强行接收无法读取的图片。  
  
2. 拍摄时间字段采用了合理的优先级  
  
读取时优先使用 DateTimeOriginal，没有时回退到 DateTime。  
  
规范化后存入 exif.dt_original，供时间线、年鉴、统计等模块使用。  
  
没有 EXIF 拍摄时间时，查询层会回退到 photos.added_at。  
  
这符合照片管理软件的基本需求。  
  
3. GPS 经纬度转换逻辑已具备基本的南北东西半球处理  
  
_gps_to_degrees() 将度分秒转换成十进制度数，并根据方向字段处理负号。  
  
导入时会读取 GPS，并在有坐标的情况下交给 auto_assign_spot() 处理鸟点归组。  
  
这是合理的数据流设计。  
  
待进一步验证： 本轮没有发现专门覆盖异常 GPS 方向字段、超范围经纬度和分母为零等边界情况的完整测试。建议后续增加，但暂不认定为已确认缺陷。  
  
4. EXIF 方向处理值得保留  
  
app/exif.py 的 load_rgb() 使用 ImageOps.exif_transpose()，AI 识别读取图像时会处理 EXIF 方向。  
  
app/media.py 的缩略图生成也使用了方向修正。  
  
这样可以减少竖拍照片被错误旋转的问题。  
  
本轮未发现足够证据认定该流程存在普遍方向错误。  
  
5. 支持格式覆盖较广  
  
SUPPORTED_EXTS 包括：  
  
* JPG/JPEG  
* PNG  
* WebP  
* HEIC/HEIF  
* MPO  
* BMP  
* TIF/TIFF  
  
同时通过 pillow_heif.register_heif_opener() 注册 HEIC/HEIF 解码器。  
  
RAW/DNG 仍然通过独立附属文件机制处理，没有将其错误地扩展成完整 RAW 管理工作流。  
  
6. 文件自带星级的读取与人工评分优先级设计合理  
  
检查了：  
  
* app/exif.py  
* app/core/importer.py  
* app/core/rating_sync.py  
* app/core/sidecar.py  
  
现有规则是：  
  
* 文件星级只读，不直接修改原始照片。  
* 导入时读取文件自带星级。  
* Sidecar 已有评分优先于文件星级。  
* SQLite 中已有人工评分优先于文件评分。  
* 补星级只针对数据库中仍为 0 的照片。  
* 非视频照片才参与文件星级补录。  
* 写回 JPEG 的功能默认关闭。  
* 开启写回后，数据库仍然是用户评分的权威来源。  
  
这套 DB + Sidecar + 文件元数据的优先级设计总体合理。  
  
7. 星级写回有较充分的专项验证  
  
tools/verify_file_rating.py 覆盖了：  
  
* XMP 元素与属性格式。  
* EXIF Rating。  
* XMP 与 EXIF 正常星级冲突。  
* RatingPercent。  
* Lightroom 拒绝旗标。  
* 自定义 XMP 命名空间前缀。  
* 大文件头部读取。  
* 60MB 文件读取性能场景。  
* 文件内容不被修改的验证。  
  
相关验证还包括复杂 EXIF 保留、JPEG 像素流不变、Windows WIC 分级读取等场景。  
  
这是本轮看到的覆盖较充分的一块。  
  
8. RAW/JPG 关联设计与产品定位一致  
  
app/core/importer.py 的 _merge_pairs() 实现：  
  
* 同目录同文件名 JPG + RAW/DNG 时，JPG 作为主照片。  
* RAW/DNG 作为附属文件。  
* 只有 RAW 时仍允许 RAW 自己成为主照片。  
* RAW 附属文件不重复参与识别和时间线展示。  
  
这符合你已经确定的产品方向。  
  
本轮没有重新登记此前第 3 轮已经发现的 _merge_pairs() 全库扫描范围问题（BT-IMP-003），避免重复编号。该问题仍应保留在总报告中，不能视为已解决。  
  
9. Sidecar 评分同步逻辑符合既定架构  
  
build_entries() 会将数据库评分写入 .birdtrace.json。  
  
apply_entry() 只在本地评分为空时补入 Sidecar 评分。  
  
这保证了本地已有人工编辑优先，也符合你明确确定的架构：  
  
* SQLite 是唯一工作存储和查询源。  
* Sidecar 是随照片目录迁移的标注镜像与恢复机制。  
* Sidecar 不参与统计、筛选和查询。  
  
tools/verify_sidecar.py 对回填、已有编辑优先、未知条目保留及写入失败后保留脏标记等行为进行了验证。  
  
⸻  
  
三、值得列入后续验证清单，但暂不登记为缺陷  
  
A. 拍摄时间时区信息  
  
目前读取 DateTimeOriginal，没有看到将 EXIF OffsetTimeOriginal 等时区信息一并存储的实现。  
  
对于跨时区拍摄的照片，软件目前主要保留相机记录的本地拍摄时间，而不是统一换算成 UTC。  
  
这不一定是错误：摄影管理软件通常也需要保留相机当地的拍摄时间。  
  
但建议确认产品口径：  
  
* 时间线是否始终使用相机记录的当地时间？  
* 跨时区连拍排序是否需要额外考虑时区偏移？  
* 是否需要保留原始时区字段？  
  
在产品口径确定前，不建议擅自改成 UTC 统一换算。  
  
B. GPS 边界数据  
  
建议未来补充：  
  
* GPS 分钟或秒超过 60。  
* 经度超过 180°。  
* 纬度超过 90°。  
* 方向字段缺失或不合法。  
* 分母为 0。  
  
这些属于输入数据健壮性测试，不代表当前正常相机 EXIF GPS 转换有缺陷。  
  
⸻  
  
四、本轮审查结论  
  
编号	优先级	问题	状态  
BT-META-001	P2	XMP 明确无星级时可能回退到旧 EXIF 星级	源码确认，待 Windows 文件分级实测  
  
本轮没有修改源码，也没有要求开发智能体提前修复。  
  
⸻  
  
五、下一轮建议  
  
第 7 轮：鸟种识别、人工确认、识别队列、候选结果和识别记录生命周期。  
  
重点审查：  
  
1. 识别任务入队、出队、取消和失败恢复。  
2. 识别结果写入 records 的一致性。  
3. 人工确认是否始终优先于 AI。  
4. 多鸟照片 rank 排序和主鸟切换。  
5. 重新识别是否覆盖人工确认、手工标注或改框记录。  
6. 单张识别与批量识别的冲突处理。  
7. Sidecar 回填与识别并发时是否可能产生重复记录。  
8. 识别线程、子进程和数据库连接的生命周期。  
  
继续遵循已冻结的识别 pipeline 原则，不擅自建议重构识别架构。  
  
第 6 轮结束。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 7 轮：鸟种识别、人工确认与识别记录生命周期  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： 识别队列、后台识别、识别结果写库、人工确认、待复核、多鸟记录、画框识别、连拍组重识别、Sidecar 并发保护。  
审查方式： 实际读取固定版本源码和专项验证脚本，静态检查代码路径。未在 Windows 实机运行本轮测试。  
  
⸻  
  
一、本轮发现的问题  
  
BT-AI-001：增量重识别可能删除用户通过画框识别手动添加的鸟种记录  
  
优先级：P1  
  
问题性质：源码确认的数据保护规则不一致，具体影响范围可以通过现有代码路径确定。  
  
1. 涉及源码  
  
* app/db.py：reset_recognition()，第 619–635 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L619-L635  
* app/db.py：_has_human_edit()，第 637–643 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L637-L643  
* app/db.py：has_human_record()，第 551–560 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L551-L560  
* app/db.py：append_record()，第 1251–1274 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L1251-L1274  
* app/ui/timeline/select_bar.py：批量重新识别入口，第 653–747 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/select_bar.py#L653-L747  
  
2. 问题产生过程  
  
先看 append_record()。  
  
用户在查看器打开「画框识别」，框选一只鸟，识别结果出来后点击「加入结果」，程序调用：  
  
lib.append_record(self.pid, rec)  
  
写入数据库的记录通常具有：  
  
* source='rebox'  
* reviewed=0（数据库默认值）  
* confirmed_code=NULL（数据库默认值）  
  
这是一条由用户主动框选并确认加入的人工操作结果。  
  
然后看 has_human_record()。  
  
该函数明确把以下三类记录认定为人工痕迹：  
  
* confirmed_code IS NOT NULL  
* reviewed=1  
* source IN ('manual','rebox')  
  
所以普通自动识别不会覆盖这条画框记录。  
  
但问题出在另一个函数 _has_human_edit()。  
  
它只检查：  
  
* reviewed=1  
* confirmed_code IS NOT NULL  
  
没有检查 source='rebox'。  
  
而 reset_recognition(scope='pending') 正是调用 _has_human_edit() 决定哪些照片可以进入增量重识别。  
  
最终形成如下结果：  
  
照片记录类型	普通自动识别是否保护	增量重识别是否保护  
人工确认记录	是	是  
手工添加且 reviewed=1	是	是  
用户画框加入、尚未复核的 rebox 记录	是	否  
普通 AI 识别记录	否	否  
  
3. 用户实际可能遇到的情况  
  
例如：  
  
1. 用户打开一张照片。  
2. 自动识别没有发现第二只鸟。  
3. 用户主动画框识别第二只鸟。  
4. 用户点击「加入结果」，查看器现在显示两条鸟种记录。  
5. 用户之后在时间线选择这张照片，执行「重新识别」并选择增量模式。  
6. 程序把该照片判断为没有人工痕迹。  
7. reset_recognition() 删除照片全部 records，包括此前用户手工加入的画框记录。  
  
这与界面向用户承诺的增量模式行为不一致。  
  
批量重新识别界面明确说明：  
  
增量模式只跑未识别/待复核/识别把握低的，人工确认过的完全不动。  
  
画框记录虽然不一定已经完成待复核页的正式确认，但它是用户主动添加的人工结果，不应在没有明确提示的情况下被当成普通 AI 结果删除。  
  
4. 还有一处不一致  
  
app/core/sidecar.py 中的 _has_human_edit() 使用：  
  
confirmed_code IS NOT NULL OR source IN ('manual','rebox')  
  
也就是说，Sidecar 回填会保护 rebox 记录，而数据库增量重识别过滤却不保护它。  
  
这说明同一条人工操作记录在三个模块里的保护标准并不完全一致：  
  
* 普通自动识别：保护。  
* Sidecar 回填：保护。  
* 增量重识别：可能不保护。  
  
5. 修复建议  
  
建议统一人工痕迹判定口径。  
  
至少应确保：  
  
* source='rebox' 的用户画框加入记录受到保护。  
* source='manual' 的手工记录受到保护。  
* 已确认、已复核记录受到保护。  
* 普通 AI 识别结果仍可以进入增量重识别。  
* 全量重识别仍保留现有明确告知并由用户确认覆盖的行为。  
  
不要简单地让所有识别记录都变成不可重识别，否则会破坏现有增量重识别功能。  
  
6. 建议增加验证  
  
在 tools/verify_burst_ops.py 或独立验证脚本中补充：  
  
1. 创建一张只有 source='rebox'、reviewed=0、confirmed_code=NULL 的照片记录。  
2. 调用 reset_recognition([pid], scope='pending')。  
3. 检查该记录是否保留。  
4. 创建普通 AI 识别记录，检查它是否仍可进入增量重识别。  
5. 创建 source='manual' 记录，检查保护行为。  
6. 检查 Sidecar 回填与数据库增量过滤的保护口径是否一致。  
  
本问题建议列为正式修复项。  
  
⸻  
  
二、本轮通过项  
  
1. 识别工作线程采用独立子进程，避免模型推理阻塞 UI  
  
涉及：  
  
app/core/worker.py  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/worker.py  
  
当前设计：  
  
* QThread 负责队列管理和数据库写入。  
* 独立子进程负责模型推理。  
* 通过 stdin/stdout 传递任务和 JSON 结果。  
* SQLite 写入留在识别工作线程。  
* 最多预发 3 个任务，形成滑动窗口。  
* 导入与识别并行时，当前波次完成后会重新检查 pending 队列。  
  
这是比较合理的隔离方式。  
  
2. 自动识别不会覆盖已有人工确认结果  
  
add_records() 在写入前调用 has_human_record()。  
  
发现人工痕迹后直接返回，不会删除或替换已有记录。  
  
这是非常重要的数据保护措施，建议保留。  
  
3. 自动识别结果整体替换，避免重复 rank  
  
add_records() 先删除同一照片旧的自动识别记录，再按顺序写入新结果。  
  
这样避免多轮识别不断叠加重复记录，产生多个 rank=1 主鸟。  
  
结合人工保护判断，整体设计合理。  
  
4. 待识别队列过滤条件合理  
  
pending_photo_ids() 排除：  
  
* 已经有识别记录的照片。  
* rec_fail 达到上限的照片。  
* 视频文件。  
  
不会让已完成识别的照片反复进入普通自动识别队列。  
  
5. 子进程异常退出具备失败计数与重新尝试机制  
  
识别进程死亡时：  
  
* 已发送但没有收到结果的任务会计入失败。  
* 子进程被清理。  
* 后续任务可以重新启动进程。  
* 达到失败上限后不再无限重试。  
  
正常失败与无鸟结果也有不同处理：  
  
* 识别失败：增加 rec_fail。  
* 成功但没有鸟种结果：mark_no_bird()。  
* 成功识别：写入 records。  
  
这几种状态没有被混成一个结果。  
  
6. 人工确认采用独立字段，不直接覆盖 AI 原始识别结果  
  
set_confirmed() 写入：  
  
* confirmed_code  
* reviewed=1  
  
视图 v_records 通过：  
  
COALESCE(r.confirmed_code, r.species_code)  
  
取得最终生效鸟种。  
  
这样保留了 AI 原始判断，同时允许用户人工纠正。  
  
这是很好的设计。  
  
7. 多鸟记录支持主鸟切换  
  
set_main_record() 调整同一照片下各条记录的 rank。  
  
查看器提供「设为主鸟」操作。  
  
不会因为更换主鸟就删除其他鸟种记录。  
  
8. 待复核覆盖所有 rank  
  
review_queue() 不只检查 rank=1。  
  
多鸟照片中的第二只、第三只低置信鸟也能进入待复核队列。  
  
这避免了低置信次要鸟绕过人工确认，直接进入鸟种统计。  
  
9. 「不是鸟」不会误删多鸟照片中的其他记录  
  
待复核页检测同一照片是否还有其他识别记录：  
  
* 多条记录时，只删除当前低置信记录。  
* 单条记录时，才允许执行整张照片的「不是鸟」操作。  
  
这一处理符合多鸟照片的实际语义。  
  
10. 画框识别支持同一照片追加多条鸟种记录  
  
append_record() 使用当前最大 rank 加一的方式追加记录，不会整体替换已有记录。  
  
这解决了早期画框识别连续加入第二只鸟时被人工优先保护机制静默拦截的问题。  
  
11. 画框识别与批量识别使用同一识别子进程协议  
  
画框识别通过 recognize_sub 现有协议传入检测框。  
  
用户确认后才调用 append_record() 写库。  
  
没有另建一套独立识别结果存储结构。  
  
12. 连拍组重识别有明确的覆盖确认  
  
burst_actions.py 在启动整组重识别前明确提示：  
  
* 现有识别结果会被覆盖。  
* 包括人工确认过的结果。  
  
只有用户确认后才启动 GroupRescueWorker。  
  
这是合理的显式破坏性操作确认。  
  
13. Sidecar 与识别结果的并发保护值得保留  
  
Sidecar 回填时：  
  
* 本地已有人工记录不会被覆盖。  
* 重复 rank 会去重。  
* 记录按顺序重新编号。  
* 已有本地评分等编辑优先。  
  
识别结果写入后会触发 Sidecar 脏标记。  
  
符合 DB 为唯一工作存储、Sidecar 为同步镜像的架构。  
  
⸻  
  
三、专项验证脚本检查  
  
本轮读取了以下脚本：  
  
验证脚本	已覆盖内容	本轮评价  
tools/verify_rebox.py	画框识别、子进程协议、追加记录、UI 刷新	覆盖较完整  
tools/verify_burst_ops.py	连拍操作、人工改判、rebox 追加、整组重识别	覆盖较完整  
tools/verify_review_perf.py	待复核页性能相关行为	有专项验证  
tools/verify_sidecar.py	Sidecar 回填、人工优先、失败恢复	覆盖较完整  
  
目前主要缺少的是：  
  
增量重识别对 source='rebox' 记录的保护测试。  
  
已有画框识别验证了追加记录，但没有覆盖这类记录进入增量重识别时是否被保护。  
  
⸻  
  
四、本轮审查结论  
  
编号	优先级	问题	状态  
BT-AI-001	P1	增量重识别可能删除用户画框加入的人工记录	源码确认，建议修复  
  
本轮没有修改源码，也没有运行 Windows 实机测试。  
  
特别说明： 普通自动识别保护人工记录、Sidecar 回填保护人工记录、整组重识别需要用户明确确认，这些现有机制应当保留。修复重点是统一增量重识别的人工痕迹判定，而不是推翻整个识别系统。  
  
⸻  
  
五、下一轮建议  
  
第 8 轮：连拍分组、组内鸟种统一、照片相似度与自动分组生命周期。  
  
重点检查：  
  
1. 连拍分组依据和时间阈值。  
2. dHash 相似度是否可能误合并不同照片。  
3. 自动分组是否会覆盖用户手动拆组、合组。  
4. 组内鸟种统一是否会覆盖人工确认。  
5. 分组规则版本变化后的重新计算。  
6. 离线照片是否影响分组。  
7. 组内重识别与普通识别并发时的数据一致性。  
8. 美学分变化后封面、分组和排序是否正确刷新。  
  
继续保持识别 pipeline 冻结原则，不把这一轮扩展成模型准确率或 AI 架构重构审查。  
  
第 7 轮结束。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 8 轮：连拍分组、组内鸟种统一与自动分组生命周期  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： dHash 连拍识别、时间链分组、封面选择、人工拆组合组、组级鸟种统一、分组锁定和后台重算。  
审查方式： 实际读取固定版本源码、数据库方法、后台线程及专项验证脚本。未在 Windows 实机运行本轮测试。  
  
⸻  
  
一、本轮发现的问题  
  
BT-BURST-001：手动「合并同鸟种相邻帧」没有时间范围过滤，可能把相隔很远的照片合并成一组  
  
优先级：P2  
  
问题性质：源码确认。  
  
1. 涉及源码  
  
* app/ui/burst_actions.py：_merge_adjacent()，第 201–250 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/burst_actions.py#L201-L250  
  
重点是第 210–218 行的 SQL 查询。  
  
2. 预期行为  
  
该功能的代码注释明确说明：  
  
把与当前照片同鸟种、拍摄时间相邻（≤2s链）但不在本组的帧并入。  
  
也就是说，用户应该能够找回：  
  
* 曾经被手动拆开的连拍照片。  
* 自动分组因哈希链断开而漏掉的相邻帧。  
* 与当前组拍摄时间接近、鸟种相同的照片。  
  
3. 实际代码行为  
  
当前查询条件包含：  
  
* p.group_id IS NOT NULL  
* p.group_id <> 当前组  
* p.group_lock = 0  
* rank=1 的有效鸟种与当前照片相同。  
  
但是没有任何拍摄时间差条件。  
  
虽然 SQL 连接了 exif 表，但没有使用 e.dt_original 过滤候选照片。  
  
因此，只要其他照片：  
  
* 已经属于另一个组；  
* 没有被人工锁定；  
* 主鸟种与当前照片相同；  
  
就可能进入候选列表，无论它们拍摄于几秒前、几小时前，甚至几年前。  
  
4. 用户可能遇到的情况  
  
例如当前组是一组 5 张的白鹭连拍。  
  
图库里另外还有：  
  
* 昨天拍摄的白鹭连拍组 3 张；  
* 上个月拍摄的白鹭连拍组 8 张；  
* 去年拍摄的白鹭连拍组 6 张。  
  
这些照片只要符合 SQL 条件，就可能全部成为候选。  
  
随后界面显示合并数量，用户确认后：  
  
merge_into_group(members + cands)  
  
会把这些照片全部设置成同一个 group_id，并设置 group_lock=1。  
  
结果可能是把不同日期、不同地点、不同拍摄场景的白鹭照片合成一个连拍组。  
  
这是与「相邻帧」功能名称和代码注释不一致的行为。  
  
5. 修复建议  
  
候选查询应真正落实拍摄时间范围。  
  
建议：  
  
1. 使用当前组的拍摄时间序列作为参照。  
2. 对候选照片计算与当前组的时间链距离。  
3. 只允许符合既定 2 秒链式规则的候选进入列表。  
4. 没有有效 EXIF 拍摄时间的照片不应使用导入时间冒充拍摄时间。  
5. 合并前可以显示候选照片数量及拍摄时间范围，避免用户误合并。  
  
注意：应沿用现有链式规则，不必简单要求候选照片与组内某一张照片的时间差都小于 2 秒，否则可能破坏长连拍链的连续性。  
  
6. 建议验证  
  
在 tools/verify_burst_ops.py 增加：  
  
* 当前组 3 张，时间集中在同一秒。  
* 另一组同鸟种照片，时间相差 1 秒，应允许候选。  
* 另一组同鸟种照片，时间相差 10 秒，不应进入候选。  
* 另一组同鸟种照片，时间相差一天，不应进入候选。  
* 另一组不同鸟种照片，即使时间相邻，也不应进入候选。  
* 人工锁定组不应被自动合并。  
  
结论：建议修复后再交付正式版。  
  
⸻  
  
二、本轮通过项  
  
1. 自动连拍分组采用时间、鸟种和感知哈希三重条件  
  
涉及：  
  
app/core/burst.py  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/burst.py  
  
当前自动分组逻辑：  
  
* 时间间隔不超过 2 秒。  
* 主鸟有效鸟种相同。  
* dHash 汉明距离不超过 10。  
* 使用链式比较，不要求组内所有照片都与第一张相似。  
  
这对真实摄影连拍比较合理。  
  
2. 不同鸟种交错拍摄不会互相拆散分组  
  
程序先按鸟种分流，再分别按拍摄时间成组。  
  
例如摄影者在同一时间段交替拍摄两只鸟，A 鸟的照片仍然可以形成自己的连拍组，B 鸟也可以形成另一组。  
  
专项验证已经覆盖这种交错场景。  
  
3. 哈希缓存机制合理  
  
photos.phash 缓存 dHash。  
  
后续重算不必反复读取所有原图计算哈希，优先使用缓存。  
  
对大型图库有实际价值。  
  
4. 哈希缺失时有明确回退规则  
  
如果某张照片没有可用哈希，程序仍可以按照时间和鸟种条件进行分组。  
  
这是有意设计，不应简单把缺失哈希视为必须拆组。  
  
但未来应继续观察损坏缩略图或无法解码图片的场景，避免异常输入被过度合并。  
  
5. 分组编号稳定  
  
group_id 使用组内最小照片 ID：  
  
g<最小photo_id>  
  
全量重算时，同一组仍能获得稳定编号。  
  
6. 手动拆组具有锁定保护  
  
split_from_group()：  
  
* 把选中照片的 group_id 置空。  
* 设置 group_lock=1。  
  
regroup_bursts() 只读取 group_lock=0 的照片。  
  
所以手动拆开的照片不会在下一次自动分组时立即被重新并回去。  
  
7. 手动合组也有锁定保护  
  
merge_into_group()：  
  
* 统一组内照片的 group_id。  
* 使用最小照片 ID 作为组编号。  
* 设置 group_lock=1。  
  
这样人工合并的组不会在普通自动重算时被打散。  
  
8. 恢复自动分组有明确入口  
  
菜单提供「恢复自动分组」。  
  
它会解除锁定并调用 regroup_bursts()，让照片重新进入自动分组流程。  
  
9. 自动分组规则具有版本管理  
  
BURST_VERSION 发生变化时，bursts_stale() 可以识别旧规则。  
  
后台重算只更新发生变化的照片行，并写入当前版本。  
  
这是合理的规则演进方式。  
  
10. 封面选择不仅考虑美学分  
  
collapse_bursts() 使用：  
  
1. 标记档位；  
2. 美学评分；  
3. 拍摄时间。  
  
选择封面。  
  
因此五星、保留等用户选片标记可以优先于单纯的美学分。  
  
这比只选择美学分最高的照片更符合摄影作品管理场景。  
  
11. 组内鸟种统一保护人工确认记录  
  
unify_burst_species()：  
  
* 只使用 EXIF 拍摄时间。  
* 不把导入时间当成拍摄时间。  
* 只让置信度达到阈值的 AI 记录参与胜出。  
* 不改写 reviewed=1 或 confirmed_code 非空的记录。  
* 没有符合阈值的胜出帧时整组不动。  
  
这几项设计值得保留。  
  
12. 自动统一后会重新计算分组  
  
BurstWorker 在启用 unify 时：  
  
1. 先重新计算鸟种统一；  
2. 再按照统一后的鸟种重新计算折叠分组。  
  
避免鸟种统一前后分组信息不一致。  
  
⸻  
  
三、待确认的设计边界，不登记为已确认缺陷  
  
BT-BURST-DESIGN-001：人工拆组锁定与自动鸟种统一是两套独立机制  
  
相关源码：  
  
* app/db.py：split_from_group()，第 1203–1214 行。  
* app/db.py：unify_burst_species()，第 3398–3479 行。  
* app/core/aesthetic_worker.py：BurstWorker.run()。  
  
目前：  
  
* 手动拆组会设置 group_lock=1。  
* 自动分组会尊重这个锁。  
* unify_burst_species() 则按照纯 EXIF 时间链处理，不检查 group_lock。  
  
这意味着一张照片即使被用户手动拆出连拍组，后续仍可能在鸟种统一阶段与时间相近的照片发生自动鸟种统一。  
  
这里需要区分两个含义：  
  
A. 用户拆组只是为了改变时间线展示。  
  
那么保留鸟种统一可能符合设计意图。  
  
B. 用户拆组意味着这些照片不应再被视为同一拍摄事件。  
  
那么鸟种统一也应该尊重人工拆组边界。  
  
现有代码注释明确把 UI 折叠分组和鸟种统一描述为两套不同的分组规则，所以暂时不将其登记为缺陷。  
  
建议你在最终修复方案制定前确认这个产品语义。不要在没有确认前直接让 unify_burst_species() 过滤所有 group_lock=1 的照片。  
  
⸻  
  
四、专项验证覆盖情况  
  
读取了：  
  
* tools/verify_burst.py  
* tools/verify_burst_ops.py  
  
现有验证覆盖：  
  
项目	覆盖情况  
时间链式分组	有  
同鸟种分组	有  
不同鸟种交错	有  
dHash 相似度	有  
缺失哈希回退	有  
无 EXIF 时间照片排除	有  
分组重算幂等	有  
封面选择	有  
时间线折叠与展开	有  
组级人工改判	有  
人工确认保护	有  
组级重新识别	有  
人工拆组、合组锁定	需补充专项覆盖  
手动合组的时间过滤	未覆盖  
  
最明显的验证缺口就是手动合组候选的时间范围。  
  
⸻  
  
五、本轮审查结论  
  
编号	优先级	问题	状态  
BT-BURST-001	P2	手动合组没有时间过滤，可能跨日期合并同鸟种照片	源码确认  
BT-BURST-DESIGN-001	待确认	人工拆组是否同时禁止自动鸟种统一	产品语义待确认  
  
本轮没有修改源码，也没有执行 Windows 实机测试。  
  
第 8 轮结束。  
  
⸻  
  
六、下一轮建议  
  
第 9 轮：美学评分、照片排序、封面选择与选片工作流。  
  
重点检查：  
  
1. 美学评分是否只修改自己的字段，不覆盖人工星级。  
2. 后台美学评分是否会重复计算或漏算。  
3. 选片三态（保留、待定、拒绝）的状态流转。  
4. 星级、保留标记、美学分的优先级是否一致。  
5. 时间线、鸟种页和年鉴的最美照片选择是否一致。  
6. 隔离照片恢复后，选片状态是否完整恢复。  
7. 批量操作失败时是否准确报告。  
8. 大图库排序、筛选和美学评分后台运行是否影响交互。  
  
继续保持 SQLite 为唯一工作存储、Sidecar 只负责镜像同步的原则。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 9 轮：美学评分、照片排序、封面选择与选片工作流  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： 美学评分、清晰度评分、自动预选、人工星级、保留/待定/拒绝、排序、封面选择及撤销机制。  
审查方式： 实际读取固定版本源码和专项验证脚本。未在 Windows 实机执行本轮测试。  
  
⸻  
  
一、本轮发现的问题  
  
BT-CULL-001：自动预选混淆了识别失败、识别完成但无鸟、尚未识别三种状态  
  
优先级：P1  
  
问题性质：源码确认。  
  
1. 涉及源码  
  
* app/core/auto_cull.py：plan_auto_cull()  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/auto_cull.py  
* app/db.py：mark_no_bird()，第 597–606 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L597-L606  
* app/db.py：pending_photo_ids()，第 584–590 行  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L584-L590  
* app/ui/auto_cull_dialog.py：_load_rows() 和 _cands()  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/auto_cull_dialog.py  
  
2. 代码中的自动预选规则  
  
当前逻辑：  
  
if not has_bird and rec_fail:  
    tier, reason = TIER_PENDING, "fail"  
elif not has_bird:  
    tier, reason = TIER_REJECT, "nobird"  
  
这里将 rec_fail 转换成了布尔值，而不是根据实际识别状态区分。  
  
3. 问题一：识别完成但没有鸟的照片被放进待定  
  
mark_no_bird() 的真实行为是：  
  
UPDATE photos  
SET rec_fail=3, cand_json=NULL  
WHERE id=?  
  
代码注释明确说明，这是识别已经完成，但没有写出鸟种的情况，例如没有检测到鸟、非鸟或低于写名阈值。  
  
但是自动预选看到 rec_fail=3 后，因为它是非零值，就会进入：  
  
pending / fail  
  
而不是预期的：  
  
reject / nobird  
  
这与自动预选模块自己的规则说明不一致：  
  
* 识别失败 → 待定  
* 无鸟 → 不要  
  
4. 问题二：尚未识别的照片可能被直接标为拒绝  
  
pending_photo_ids() 明确将：  
  
* 没有识别记录；  
* rec_fail < 3；  
* 非视频；  
  
的照片视为待识别照片。  
  
但自动预选的 _load_rows() 没有排除这类照片。  
  
因此，尚未识别的照片如果没有鸟种记录、rec_fail=0，就会被判断为：  
  
reject / nobird  
  
这意味着用户在一个包含尚未识别照片的时间范围内执行自动预选，可能把尚未完成识别的照片直接批量标为拒绝。  
  
5. 为什么这是重要问题  
  
这里不只是显示统计数字不准确。  
  
自动预选会把结果真正写入 photos.pick，并同步 Sidecar。  
  
虽然自动预选支持 Ctrl+Z 整批撤销，但用户可能没有意识到尚未识别的照片已经被标为拒绝。  
  
因此不能把这两种状态混为一谈。  
  
6. 修复建议  
  
建议先明确识别状态，再执行自动预选：  
  
照片状态	建议处理  
已识别出鸟种，且置信度合格	进入评分门档和批次排名  
已确认无鸟（rec_fail=3，无识别记录）	按无鸟规则处理  
识别失败但仍可重试（rec_fail=1/2）	待定  
尚未识别（rec_fail=0，无记录）	待定，不应直接拒绝  
有低置信鸟种记录	待定  
已有人工星级或选片标记	完全不动  
  
最好将识别状态判定集中在一个明确的方法中，避免不同功能各自把 rec_fail 解释成不同含义。  
  
7. 建议验证  
  
扩展 tools/verify_auto_cull.py：  
  
* rec_fail=3 且无记录：验证无鸟处理。  
* rec_fail=1 且无记录：验证识别失败待定。  
* rec_fail=2 且无记录：验证识别失败待定。  
* rec_fail=0 且无记录：验证尚未识别，不得自动拒绝。  
* 有鸟种记录但置信度低：待定。  
* 已有人工星级、保留、拒绝：自动预选完全不修改。  
* 执行自动预选后 Ctrl+Z：所有原状态完整恢复。  
  
结论：建议列入正式版修复清单。  
  
⸻  
  
BT-CULL-002：美学评分没有先处理 EXIF 方向，可能给旋转照片打出不准确的分数  
  
优先级：P2  
  
问题性质：源码确认，实际评分影响待验证。  
  
1. 涉及源码  
  
* app/ai/aesthetic.py：AestheticScorer.score_file()  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ai/aesthetic.py#L32-L45  
* 对照：app/media.py 缩略图处理流程  
    https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/media.py  
  
2. 当前实现  
  
美学评分器直接执行：  
  
with Image.open(path) as im:  
    im = im.convert("RGB").resize(  
        (INPUT_SIZE, INPUT_SIZE), Image.LANCZOS)  
  
这里没有调用：  
  
ImageOps.exif_transpose(im)  
  
3. 为什么有影响  
  
部分相机照片的真实方向由 EXIF Orientation 标记决定，而不是直接存储为已经旋转过的像素。  
  
例如：  
  
* 实际拍摄的是竖幅鸟照；  
* JPEG 像素数据仍然是横向存储；  
* EXIF 标记要求显示时旋转 90 度。  
  
如果美学评分器直接读取像素并缩放，模型看到的就可能是横向错误方向的画面。  
  
这会影响模型对主体位置、构图和画面布局的判断。  
  
尤其鸟类摄影中，竖幅照片、飞行姿态和鸟体在画面中的位置都可能影响评分。  
  
4. 修复建议  
  
美学评分前先应用 EXIF Orientation，再转 RGB 和缩放。  
  
应保持现有 TOPIQ 模型、评分范围和数据库字段不变。  
  
不要因此重新设计整个美学评分系统。  
  
5. 建议验证  
  
增加两张视觉内容相同的测试照片：  
  
* 一张已经物理旋转的 JPEG；  
* 一张像素方向未旋转、但带有对应 EXIF Orientation 的 JPEG。  
  
评分前将两张图规范化到同一方向，比较结果。  
  
同时检查评分器对普通横幅、竖幅和异常 EXIF 的处理。  
  
结论：建议修复。  
  
⸻  
  
二、本轮通过项  
  
1. 人工星级与 AI 美学评分分离  
  
数据库中：  
  
* photos.rating：人工星级。  
* photos.aesthetic：AI 美学评分。  
  
set_rating() 只修改人工星级，set_aesthetic() 只修改美学分。  
  
美学评分不会覆盖用户的星级。  
  
这符合人工判断优先的产品原则。  
  
2. 美学评分采用后台线程  
  
AestheticWorker：  
  
* 只处理有识别记录且没有美学分的照片。  
* 每 20 张提交一次。  
* 解码失败的单张照片不会中断整批任务。  
* 模型缺失时不会影响正常使用。  
  
美学分写库后会触发相关页面刷新和连拍封面重新计算。  
  
3. 清晰度评分采用独立字段  
  
新增 photos.sharpness，与美学分和人工星级分离。  
  
清晰度评分用于自动预选，不会覆盖人工评分。  
  
SharpnessWorker 也采用后台线程和分批计算，支持停止。  
  
4. 自动预选不会修改已有人工星级  
  
AutoCullDialog._load_rows() 明确排除：  
  
* 已有星级；  
* 已有保留/待定/拒绝标记；  
* 视频；  
* 原图离线的照片。  
  
自动预选只处理尚未人工处理的候选照片。  
  
5. 自动预选采用批内相对排名  
  
app/core/auto_cull.py：  
  
* 清晰度百分位权重：65%。  
* 美学百分位权重：35%。  
* 默认保留比例：30%。  
* 默认拒绝比例：30%。  
* 其余进入待定。  
  
配额取整、比例超过 100%、并列值等都有确定性处理。  
  
这比直接拿不同拍摄批次的原始分数进行比较更合理。  
  
6. 同姿态近重复有单独处理  
  
同鸟种、时间距离不超过 120 秒、dHash 汉明距离不超过 6 的照片会进入同姿态簇。  
  
簇内只保留排名最高的一张，其余标记为 same_pose。  
  
不同姿态、不同鸟种或时间相距较远的照片不会因为这一规则被直接合并。  
  
7. 自动预选整批只产生一步撤销记录  
  
MarkUndo.push_pick() 在修改前保存原值。  
  
自动预选的所有结果作为一个撤销步骤。  
  
Ctrl+Z 可以整批恢复原有状态，包括备注。  
  
这一设计很好，应该保留。  
  
8. 人工三态与备注流转清晰  
  
set_pick() 支持：  
  
* keep：保留；  
* pending：待定；  
* reject：拒绝；  
* 空字符串：清除状态。  
  
批量修改三态时，如果没有明确传入备注，不会清除已有备注。  
  
明确清除三态时，备注也一起清除。  
  
9. 隔离操作保留照片记录  
  
quarantine_move() 不会删除照片数据库记录，而是移动文件并更新路径。  
  
同时保存隔离前的选片状态和备注，恢复时可以还原。  
  
这比直接删除拒绝片安全得多。  
  
10. 标记档位优先于单纯美学分  
  
mark_tier_sql() 将选片标记和星级转换为统一排序档位。  
  
主要排序逻辑：  
  
* 拒绝片垫底；  
* 5 星优先；  
* 4 星次之；  
* 3 星次之；  
* 未评星的保留片优先于普通未评星；  
* 1 星、2 星处于较低档位。  
  
这能够避免低星照片仅凭美学模型分数就压过用户明确肯定的照片。  
  
11. 鸟种页照片墙允许查看拒绝片  
  
photos_of_species() 没有简单地过滤拒绝片，而是把它们排在最后。  
  
这是正确的浏览逻辑：拒绝不代表从图库中消失。  
  
12. 鸟种封面选择遵循标记档位和美学分  
  
species_overview() 的封面查询使用标记档位优先、美学分次之、拍摄时间辅助排序。  
  
不会只因为一张照片导入较早就选它作为封面。  
  
13. 年度精选十八图有去重机制  
  
best_of_year()：  
  
* 优先每个鸟种选一张。  
* 不足时才考虑同种第二张。  
* 第二张还要通过感知哈希差异和美学门槛。  
* 同一连拍组的照片不会因为姿态有变化就轻易重复占位。  
* 拒绝片不参与年度精选。  
  
这符合年度摄影精选的用途。  
  
14. 年鉴和美学评分有专项验证  
  
tools/verify_aesthetic.py 覆盖：  
  
* 模型评分范围；  
* 模糊照片与清晰照片的相对评分；  
* 后台评分回填；  
* 鸟种照片排序；  
* 鸟种封面；  
* 年度十八图；  
* 年度报告；  
* 查看器美学分读取。  
  
tools/verify_auto_cull.py 覆盖自动预选的配额、门档、同姿态簇、确定性、撤销和 UI 流程。  
  
需要注意：脚本存在不等于本轮已执行。  
  
⸻  
  
三、本轮验证缺口  
  
现有专项测试仍建议增加：  
  
1. 自动预选对 rec_fail=3 的无鸟照片的处理。  
2. 自动预选对 rec_fail=0 的未识别照片的处理。  
3. EXIF Orientation 对美学评分的影响。  
4. 美学模型文件存在但损坏、无法创建 ONNX Session 时的异常处理。  
5. 美学评分中断后重新启动的补算行为。  
6. 同一批照片重复执行自动预选时，是否能明确展示上次已处理状态。  
  
其中第 1、2 项属于本轮已确认问题，不只是测试建议。  
  
⸻  
  
四、本轮审查结论  
  
编号	优先级	问题	状态  
BT-CULL-001	P1	自动预选混淆无鸟、识别失败和未识别状态	源码确认  
BT-CULL-002	P2	美学评分没有应用 EXIF Orientation	源码确认，影响待验证  
  
本轮结束。  
  
⸻  
  
五、下一轮建议  
  
第 10 轮：照片导出、分享卡、静态图库站与隐私边界。  
  
重点检查：  
  
1. 导出是否正确保留人工星级、鸟种和 EXIF 信息。  
2. 分享卡是否会错误显示未确认的 AI 鸟种。  
3. 静态图库站是否严格排除拒绝片和待定片。  
4. 导出照片是否可能泄露不应公开的 GPS 信息。  
5. 鸟点名称、坐标、个人备注是否进入公开数据。  
6. 导出中途失败是否留下不完整文件。  
7. 大批量导出是否有取消、进度和失败明细。  
8. 便携版在换电脑、换目录后的导出路径是否可靠。  
  
继续坚持：SQLite 是唯一工作存储和查询源，Sidecar 只承担镜像同步，不改变这一架构。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 10 轮：照片导出、分享卡、静态图库站与隐私边界  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： 照片导出、分享卡、静态图库站生成、Cloudflare Pages 同步、公开数据隐私。  
审查方式： 实际读取固定版本源码、数据生成逻辑、同步逻辑和专项验证脚本。未在 Windows 实机执行本轮测试。  
  
⸻  
  
一、本轮发现的问题  
  
BT-PRIV-001：静态图库站重新生成时不清理旧图片，可能导致已经撤下的照片继续公开  
  
优先级：P1  
  
问题性质：源码确认。  
  
1. 涉及源码  
  
* app/core/static_site.py：build_site()，第 990–997 行及后续图片生成部分。  
* app/core/site_sync.py：scan_folder()，第 208–220 行。  
* app/core/site_sync.py：build_manifest()，第 223–265 行。  
  
源码链接：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/static_site.py#L990-L997  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/site_sync.py#L208-L220  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/site_sync.py#L223-L265  
  
2. 问题根源  
  
静态站生成时：  
  
img_dir = dest / "images"  
img_dir.mkdir(parents=True, exist_ok=True)  
  
这里只创建目录，没有清空旧图片。  
  
随后程序只针对当前 need 集合中的照片生成缩略图。  
  
例如第一次生成网站时，照片 A 被选中，生成：  
  
* A.256.webp  
* A.640.webp  
* A.1280.webp  
* A.1920.webp  
  
后来用户把照片 A 标记为拒绝，或者照片离线、从当前网站数据中被移除。  
  
第二次生成时，A 不再属于当前需要生成的图片集合，但原有文件没有被删除。  
  
3. 为什么会影响公开发布  
  
site_sync.scan_folder() 使用 os.walk() 遍历整个网站目录。  
  
它不会只检查 gallery.json 中引用的图片，而是将目录中实际存在的文件全部加入清单。  
  
build_manifest() 又会对这些文件逐个计算 Hash，并加入部署 manifest。  
  
因此：  
  
1. 旧图片仍留在本地网站目录。  
2. 同步功能重新扫描整个目录。  
3. 旧图片被重新纳入部署文件清单。  
4. 新部署仍可能包含已经从网站内容中撤下的照片。  
  
这意味着用户以为已经从网站撤下的照片，实际上可能仍然能通过原来的图片 URL 访问。  
  
这不是单纯的磁盘垃圾问题，而是一个公开发布的数据撤回问题。  
  
4. 用户实际可能遇到的场景  
  
* 某张鸟照后来发现识别错误，决定撤下。  
* 某张照片拍到了不希望公开的内容。  
* 某张照片包含不适合公开的拍摄场景。  
* 用户把某个鸟种或作品集从公开站点中移除。  
* 用户发现某张照片的公开展示存在隐私风险。  
  
即使当前网页已经没有该照片的入口，旧图片文件仍可能被保留并重新发布。  
  
5. 修复建议  
  
建议把静态站生成改为安全的完整构建流程：  
  
1. 先在独立临时目录生成完整新站点。  
2. 生成过程中只写入本次数据实际引用的图片。  
3. 校验 HTML、JSON、图片引用及文件清单。  
4. 确认构建成功后，再替换旧站点目录。  
5. 旧目录整体清理，不能只覆盖新增文件。  
6. 如果构建失败，保留原来完整的站点，不应留下半新半旧状态。  
  
不要直接在旧目录里逐张覆盖并寄希望于没有遗留文件。  
  
6. 建议验证  
  
扩展 tools/verify_static_site.py：  
  
测试 A：照片被拒绝后重新生成  
  
* 第一次生成包含照片 A 的站点。  
* 确认 A 的 256、640、1280、1920 文件存在。  
* 将 A 标记为拒绝。  
* 使用相同的 dest 再生成一次。  
* 检查 A 的所有图片文件均不存在。  
  
测试 B：照片离线后重新生成  
  
* 第一次生成包含照片 B 的站点。  
* 删除或移走 B 的原图。  
* 使用相同 dest 再次生成。  
* 检查 B 的所有旧图片文件均被清除。  
  
测试 C：同步清单  
  
* 第二次生成后调用 site_sync.build_manifest()。  
* 检查 manifest 中不存在 A、B 的任何旧图片路径。  
  
测试 D：构建中途失败  
  
* 模拟图片生成或页面生成失败。  
* 检查原来完整的站点仍然可用。  
* 不允许出现部分替换后的混合站点。  
  
结论：正式版发布前应修复。  
  
⸻  
  
BT-PRIV-002：分享卡默认地点可能直接暴露精确鸟点  
  
优先级：P2  
  
问题性质：源码确认的隐私风险，是否改变默认行为属于产品设计决定。  
  
1. 涉及源码  
  
* app/ui/share_dialog.py：第 389–395 行。  
* app/ui/share_dialog.py：_default_place()，第 472–487 行。  
  
源码链接：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/share_dialog.py#L389-L395  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/share_dialog.py#L472-L487  
  
2. 当前行为  
  
分享卡地点输入框默认调用：  
  
self.place_edit = QLineEdit(self._default_place())  
  
而 _default_place() 会：  
  
* 读取照片所属城市；  
* 读取鸟点简称或鸟点名称；  
* 将城市与鸟点名称拼接；  
* 没有城市时，使用地区名称，再追加鸟点名称。  
  
也就是说，用户打开分享卡时，地点字段可能已经自动填入：  
  
上海市·某某观鸟点  
  
用户不需要主动输入精确鸟点名称。  
  
3. 风险  
  
对普通常见鸟类，公开地点名称可能没有太大问题。  
  
但对稀有鸟类、繁殖地、巢址或敏感观测地点，公开精确鸟点名称可能让其他人推断出具体位置。  
  
目前代码注释已经意识到这一点：  
  
发稀有鸟前手动删，鸟点=精确位置。  
  
但这是依赖用户记忆的保护措施。  
  
用户可能只想生成一张漂亮的分享卡，并没有意识到地点字段已经带入了具体鸟点。  
  
4. 建议  
  
建议明确区分：  
  
* 默认公开地点：国家、省市或用户设置的模糊地区。  
* 精确鸟点：只有用户主动选择后才加入分享卡。  
  
也可以保留当前地点字段编辑能力，但增加醒目的隐私提醒。  
  
不建议未经确认就彻底删除地点显示功能，因为地点本身也是鸟类摄影作品的重要信息。  
  
结论：建议作为分享卡隐私体验优化项。  
  
⸻  
  
二、本轮通过项  
  
1. 静态站没有直接上传原图  
  
static_site.py 使用 ensure_thumbnail() 生成多个尺寸的 WebP 展示图。  
  
当前规格包括：  
  
* 256：全站缩略图。  
* 640：代表图、月墙等中等尺寸。  
* 1280：鸟种详情代表图和 Hero。  
* 1920：灯箱展示图。  
  
没有把原始照片直接复制进网站目录。  
  
这符合本地优先的设计方向。  
  
2. 静态站核心照片查询设置了公开门槛  
  
SITE_OK_SQL 排除：  
  
* 视频；  
* 拒绝片；  
* 待定片；  
* 1 星和 2 星低星照片。  
  
核心鸟种照片查询还要求：  
  
* 已确认鸟种，或者  
* 识别置信度达到 0.5。  
  
这是一个合理的公开内容过滤基础。  
  
3. 鸟点名称和 GPS 坐标没有进入静态站核心照片数据  
  
site_data() 的核心照片查询没有选择：  
  
* 鸟点名称；  
* 鸟点经纬度；  
* 本地文件路径；  
* pick_note；  
* EXIF Artist。  
  
静态站公开地区只使用地区 ID 和省市显示名称。  
  
4. 静态站隐私专项测试已经覆盖关键字段  
  
tools/verify_static_site.py：  
  
* 检查鸟点名称不出现在地区页面和 gallery.js。  
* 检查 "lat"、"lon"、"path"、"gps"、"artist"、"pick_note" 等隐私键不出现在站点数据中。  
* 检查 HTML、CSS、JS 不包含本机路径片段。  
  
这些都是值得保留的验证。  
  
但本轮发现的旧图片残留问题不在现有测试覆盖范围内。  
  
5. 用户数据进入 HTML 时有转义处理  
  
static_site.py 的 _e() 使用 html.escape()。  
  
鸟种名、地区名、创建者等用户数据进入 HTML 时有转义。  
  
这是必要的安全措施，可以降低用户自定义文本造成 HTML 注入的风险。  
  
6. 静态站公开内容与本地数据库分离  
  
站点数据由 lib.site_data() 生成，再写入独立的 gallery.json 和 HTML 页面。  
  
公开站点不直接访问用户本地 SQLite 数据库。  
  
这符合静态站可独立部署的架构。  
  
7. 普通导出默认排除拒绝片  
  
app/core/exporter.py 的 select_range() 支持：  
  
* 排除拒绝片；  
* 选择全部；  
* 只导出保留片；  
* 只导出待定片；  
* 只导出拒绝片。  
  
导出向导默认选择排除拒绝片。  
  
同时允许用户明确选择其他状态，逻辑清晰。  
  
8. 导出采用复制和原地重命名两种模式  
  
复制模式不修改原图。  
  
原地重命名模式有明确警告，执行后只更新成功文件对应的数据库路径。  
  
同名冲突采用安全编号或两段式临时改名，不直接覆盖目标文件。  
  
9. 导出失败不会把未成功文件写入数据库新路径  
  
execute_plan() 返回实际成功和失败的文件列表。  
  
apply_rename_to_db() 只处理成功列表中的照片。  
  
专项验证还覆盖了改名失败时数据库路径保持不变的情况。  
  
10. 分享卡没有直接把 GPS 坐标绘制到卡片上  
  
分享卡使用的是可编辑的文字地点字段，而不是把经纬度数值直接输出到图片。  
  
不过鸟点名称仍然可能暴露具体地点，见 BT-PRIV-002。  
  
11. 分享卡的拍摄参数可以关闭  
  
机身、镜头、焦距、光圈、快门和 ISO 等参数由独立开关控制。  
  
关闭后会重新渲染，不会只是隐藏预览而仍然把文字画进成品。  
  
12. 分享卡署名有明确的来源优先级  
  
照片级版权覆盖、库级默认、EXIF Artist 和用户手动编辑有明确优先级。  
  
用户能够修改最终分享卡上的拍摄者署名，不会强制使用 EXIF Artist。  
  
13. 分享卡与批量分享卡共用渲染逻辑  
  
批量分享卡复用 render_card() 和相同的信息整理方法。  
  
减少单张与批量输出出现不同效果的风险。  
  
14. 静态站同步使用文件 Hash 和 manifest  
  
site_sync.py 会为站点文件计算 Hash，并建立部署 manifest。  
  
已有内容可以跳过重复上传。  
  
这有利于降低重复上传的流量和时间成本。  
  
⸻  
  
三、本轮待确认的设计边界  
  
BT-PRIV-DESIGN-001：普通照片复制导出是否需要提供去除 GPS 元数据的选项  
  
当前普通导出使用 shutil.copy2()，复制原文件。  
  
这符合用户希望保留原图及其元数据的常规需求。  
  
但相机原始照片可能包含 EXIF GPS 坐标。  
  
因此：  
  
* 复制导出本身不会主动清除原图 GPS。  
* 用户如果把导出的文件上传到其他平台，GPS 可能随原文件一起保留。  
* 静态图库站则采用重新生成的 WebP 展示图，不直接上传原图。  
  
这两种导出行为应该明确区分。  
  
建议考虑增加可选的隐私导出模式：  
  
* 原样导出：保留原始元数据。  
* 隐私导出：移除 GPS 等敏感元数据。  
  
但不要默认破坏原始照片的 EXIF，也不要把普通导出擅自改成有损处理。  
  
此项需要产品决定，不登记为现有功能缺陷。  
  
⸻  
  
四、本轮专项验证覆盖情况  
  
项目	当前覆盖情况  
普通导出范围筛选	有  
日期、鸟种、鸟点筛选	有  
选片三态筛选	有  
复制和原地重命名	有  
重名安全编号	有  
RAW/JPG 成对处理	有  
改名后数据库路径同步	有  
导出失败处理	有  
分享卡 EXIF 显隐	有  
分享卡中文/英文界面	有  
分享卡布局和构图	有  
静态站拒绝片过滤	有  
静态站低置信鸟种过滤	有  
静态站 GPS/本地路径隐私检查	有  
静态站重建后的旧图片清理	无  
静态站同步 manifest 旧图片排除	无  
分享卡精确鸟点默认公开提醒	需改进  
普通导出 GPS 去除选项	产品设计待确认  
  
⸻  
  
五、本轮审查结论  
  
编号	优先级	问题	状态  
BT-PRIV-001	P1	静态站重建不清理旧图片，可能重新公开已撤下的照片	源码确认  
BT-PRIV-002	P2	分享卡地点默认包含精确鸟点名称	源码确认的隐私风险  
BT-PRIV-DESIGN-001	待确认	普通导出是否增加 GPS 隐私导出模式	产品设计待确认  
  
本轮没有修改源码，也没有执行 Windows 实机测试。  
  
第 10 轮结束。  
  
⸻  
  
六、下一轮建议  
  
第 11 轮：鸟点地图、GPS 处理、地区统计与地图服务。  
  
重点检查：  
  
1. EXIF GPS 与手动鸟点之间的优先级。  
2. 坐标格式、经纬度边界和异常值处理。  
3. 鸟点修改、删除、合并后照片关联是否正确。  
4. 地图上的照片位置是否可能错位。  
5. 中国大陆和海外地区坐标是否使用一致规则。  
6. 地图服务不可用时是否有可靠降级。  
7. 鸟点数据在 Sidecar 中的同步与恢复。  
8. 地图截图、导出和分享是否泄露敏感鸟点。  
  
继续保持 SQLite 是唯一工作存储和查询源，Sidecar 只负责随照片目录迁移的标注镜像。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 11 轮：鸟点地图、GPS 处理、地区统计与地图服务  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： EXIF GPS 解析、WGS84/GCJ-02 转换、POI 搜索、鸟点创建编辑删除、自动归组、地图 Marker、地区统计、Sidecar 鸟点同步。  
审查方式： 实际读取固定版本源码和相关验证脚本。未在 Windows 实机执行本轮测试。  
  
⸻  
  
一、本轮发现的问题  
  
BT-MAP-001：地图 Marker 使用 innerHTML 插入鸟点名称，存在持久化脚本注入风险  
  
优先级：P1  
  
问题性质：源码确认。  
  
1. 涉及源码  
  
app/ui/amap_view.py  
  
* MapLibre 地图版本：第 81–89 行。  
* 高德地图版本：第 195–201 行。  
  
链接：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/amap_view.py#L81-L89  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/amap_view.py#L195-L201  
  
2. 当前实现  
  
两个地图引擎的 Marker 都采用类似逻辑：  
  
var div=document.createElement('div');  
div.className='pin';  
var ph=d.thumb ? "<img src='"+d.thumb+"'>" :  
    "<span class='noimg'>🐦</span>";  
div.innerHTML=ph+"<div class='nm'>"+d.name+"</div>";  
  
这里把 d.name 直接拼进 HTML 字符串，再交给 innerHTML 解析。  
  
3. 为什么存在风险  
  
鸟点名称不是固定常量，而是用户可编辑的数据。  
  
数据来源包括：  
  
* 用户手动创建的鸟点名称；  
* POI 搜索结果；  
* Sidecar 从其他电脑回填的鸟点名称。  
  
如果名称中包含 HTML 标签或事件属性，浏览器可能将其解释为实际 DOM 内容，而不是普通文字。  
  
这属于典型的 DOM XSS（跨站脚本注入）模式。  
  
尤其需要注意 Sidecar：它是跨电脑迁移数据的机制，不能假定其中所有文本都一定来自当前这台电脑的用户。  
  
4. 影响范围  
  
目前直接受影响的是地图 Marker 名称显示。  
  
在 Qt WebEngine 环境中，注入内容运行于地图页面的 JavaScript 上下文。具体能够影响到哪些本地功能，需要在隔离测试环境中验证；本轮不把尚未验证的影响扩大描述。  
  
但直接使用 innerHTML 插入不可信名称已经足以确认安全问题。  
  
5. 修复建议  
  
不需要修改地图架构，也不需要改变 WGS84/GCJ-02 数据流。  
  
建议：  
  
1. Marker 外层结构继续由 JavaScript 创建。  
2. 图片使用 createElement('img') 创建。  
3. 鸟点名称使用 textContent 设置。  
4. 不再将用户数据拼入 innerHTML。  
5. 对 POI 返回名称也采取相同处理，不能只保护手动创建的鸟点。  
6. 高德版和 MapLibre 版统一修复。  
  
6. 建议验证  
  
增加地图安全专项测试：  
  
* 鸟点名称包含 <script>。  
* 鸟点名称包含 <img onerror=...>。  
* 鸟点名称包含引号、尖括号和特殊字符。  
* Sidecar 导入上述名称后打开地图。  
* 两种地图引擎分别检查 DOM。  
* 验证名称原样显示为普通文字，不执行任何脚本。  
  
结论：建议作为正式版安全修复项。  
  
⸻  
  
BT-MAP-002：编辑鸟点时无法清空已有经纬度  
  
优先级：P2  
  
问题性质：源码确认。  
  
1. 涉及源码  
  
* app/ui/map_page.py：SpotEditDialog._save()，第 220–250 行。  
* app/db.py：Library.update_spot()，第 1746–1768 行。  
  
链接：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/map_page.py#L220-L250  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L1746-L1768  
  
2. 当前实现  
  
UI 中：  
  
lat = self._num(self.lat_edit.text())  
lon = self._num(self.lon_edit.text())  
  
用户清空输入框后，_num() 返回 None。  
  
但数据库更新方法采用：  
  
lat if lat is not None else cur["lat"]  
lon if lon is not None else cur["lon"]  
  
因此：  
  
* 原来有坐标；  
* 用户清空纬度和经度；  
* 点击保存；  
* 数据库仍保留旧坐标。  
  
3. 用户实际遇到的情况  
  
例如一个鸟点最初由 GPS 自动创建，后来发现坐标不准确。  
  
用户希望：  
  
* 保留鸟点名称；  
* 保留备注；  
* 取消错误坐标；  
* 暂时把它作为没有坐标的普通鸟点。  
  
但目前清空输入框无法达到这个结果。  
  
用户可能以为已经清除，实际上地图仍然会显示旧位置。  
  
4. 修复建议  
  
需要区分三种状态：  
  
* 参数未提供：保留原值。  
* 用户明确清空：写入 SQL NULL。  
* 用户输入合法坐标：更新为新值。  
  
可以采用显式字段更新标志或专门的清空参数，不要继续用 None 同时代表“未修改”和“清空”。  
  
同时保持 update_spot() 对其他字段的兼容。  
  
5. 建议验证  
  
* 有坐标的鸟点清空经纬度后保存，数据库应为 NULL。  
* 只修改名称，原坐标应保留。  
* 修改坐标后，Sidecar 应同步新坐标。  
* 清空坐标后，Sidecar 应同步为无坐标。  
* 删除鸟点仍应解除照片挂载，而不删除照片。  
  
结论：建议修复。  
  
⸻  
  
BT-MAP-003：EXIF GPS 解析没有验证经纬度及度分秒范围  
  
优先级：P2  
  
问题性质：源码确认，异常数据的实际影响待验证。  
  
1. 涉及源码  
  
app/exif.py：  
  
* _gps_to_degrees()，第 24–36 行。  
* read_exif() 中 GPS 读取，第 170–190 行。  
  
链接：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/exif.py#L24-L36  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/exif.py#L170-L190  
  
2. 当前实现  
  
GPS 转换函数主要执行：  
  
return float(d) + float(m) / 60 + float(s) / 3600  
  
随后根据 N/S、E/W 判断正负。  
  
没有进一步验证：  
  
* 纬度是否在 -90 到 90 之间；  
* 经度是否在 -180 到 180 之间；  
* 分钟是否在 0 到 60 范围内；  
* 秒是否在 0 到 60 范围内；  
* GPS Ref 是否是有效方向值；  
* 是否出现 NaN 或无穷值。  
  
3. 为什么需要关注  
  
正常相机写入的 EXIF GPS 通常不会出现这些问题。  
  
但软件面对的图片来源并不只有相机：  
  
* 手机照片；  
* 社交平台下载照片；  
* 第三方软件修改过的照片；  
* 转码过的照片；  
* 有损坏或异常 EXIF 的照片。  
  
如果异常坐标被当成有效 GPS 保存，后续可能影响：  
  
* 鸟点自动归组；  
* 最近鸟点计算；  
* 地图定位；  
* 地区统计。  
  
4. 修复建议  
  
建议在 EXIF 解析边界做统一验证：  
  
1. 经纬度必须是有限数值。  
2. 纬度和经度必须在合法范围内。  
3. 分、秒必须符合 GPS DMS 范围。  
4. Ref 只接受 N/S 和 E/W。  
5. 无效 GPS 返回 (None, None)，不影响其他 EXIF 字段读取。  
  
不应因为 GPS 异常就放弃整张照片的拍摄时间、相机信息和其他元数据。  
  
5. 建议验证  
  
增加 EXIF GPS 边界测试：  
  
* 正常北纬、南纬、东经、西经。  
* 纬度 90°、经度 180°边界。  
* 纬度大于 90°。  
* 经度大于 180°。  
* 分钟或秒大于等于 60。  
* 错误 Ref。  
* NaN、Inf。  
* GPS 字段缺失。  
  
结论：建议修复。  
  
⸻  
  
二、本轮通过项  
  
1. SQLite 中的鸟点坐标以 WGS84 为统一真值  
  
app/core/gcj02.py 明确区分：  
  
* WGS84：照片 GPS 和 SQLite 鸟点坐标。  
* GCJ-02：高德地图和高德 POI 坐标。  
  
地图显示前进行 WGS84 → GCJ-02 转换。  
  
地图取点后进行 GCJ-02 → WGS84 逆转换。  
  
这条架构正确，应该保持。  
  
2. 中国大陆外坐标不进行 GCJ-02 偏移  
  
out_of_china() 对中国范围进行判断。  
  
境外坐标直接返回，不做偏移。  
  
这适合 BirdTrace 同时管理国内和全球鸟类摄影地点的需求。  
  
注意：边界判定是粗略矩形范围，不是精确行政边界判断。  
  
3. POI 坐标转换有专项验证  
  
tools/verify_spot_poi.py 覆盖：  
  
* 高德 POI 使用 GCJ-02。  
* wgs=True 的坐标不重复纠偏。  
* POI 选中后转为 WGS84 入库。  
* 同名 POI 复用既有鸟点。  
* 旧的无坐标鸟点可以补坐标。  
* 已有坐标不会被同名 POI 覆盖。  
  
4. 地图选点返回 WGS84  
  
MapPickDialog 通过 picked_wgs84 返回坐标。  
  
地图页面内部转换由 AmapView 负责。  
  
上层不需要知道地图引擎内部使用 GCJ-02。  
  
这是良好的模块边界。  
  
5. 鸟点自动归组使用地表距离  
  
app/core/spots.py 使用 Haversine 计算距离。  
  
导入 GPS 照片时，300 米内自动归入最近鸟点，否则创建新鸟点。  
  
对普通观鸟摄影地点管理来说，这是合理的默认策略。  
  
6. 删除鸟点不会删除照片  
  
delete_spot()：  
  
* 将关联照片的 spot_id 置空；  
* 删除鸟点本身；  
* 保留照片记录。  
  
这符合用户预期。  
  
7. 鸟点改名、改坐标和删除会触发 Sidecar 同步  
  
update_spot()、delete_spot() 都调用 _sidecar_touch()。  
  
set_photo_spot()、set_photos_spot() 也会标记相关照片目录。  
  
第 8 轮以前曾经重点关注过鸟点修改后 Sidecar 是否同步；当前固定版本已经包含这项维护逻辑。  
  
8. Sidecar 鸟点回填有本地优先机制  
  
_resolve_spot()：  
  
* 优先复用同名鸟点；  
* 否则尝试 50 米内的已有鸟点；  
* 再创建新鸟点。  
  
Sidecar 回填不会无条件覆盖本地已有照片编辑。  
  
这符合 SQLite 唯一工作存储的原则。  
  
9. 删除鸟点时 Sidecar 会同步解除挂载  
  
先对关联照片目录标脏，再解除照片挂载并删除鸟点。  
  
Sidecar 最终可以反映 spot=None。  
  
10. 批量挂载鸟点有时间分段机制  
  
segment_by_time()：  
  
* 按日期拆分；  
* 可按时间间隔拆分；  
* 未知时间照片单独处理；  
* 同一段内按拍摄时间排序。  
  
tools/verify_spot_segments.py 还覆盖了 520 张照片的分批取数，避免 SQLite 参数数量限制导致失败。  
  
11. 鸟点详情支持鸟种和时间筛选  
  
SpotDetailDialog：  
  
* 鸟种筛选；  
* 年、月、日时间树；  
* 惰性创建月份网格；  
* 窗口大小变化后重新排列。  
  
这是一个比较完整的鸟点浏览工作流。  
  
12. 地图 Marker 有聚合机制  
  
高德地图使用 MarkerCluster。  
  
MapLibre 版本使用屏幕距离聚合。  
  
避免大量鸟点全部展开时 Marker 相互遮挡。  
  
13. 地图引擎与 POI 搜索分离  
  
POI 搜索使用高德 Web 服务接口。  
  
地图显示可以使用高德 JS 或 MapLibre。  
  
这意味着地图显示引擎的选择不必改变 POI 搜索的数据来源。  
  
⸻  
  
三、地图服务与离线降级观察  
  
BT-MAP-DESIGN-001：地图依赖联网，但不应影响本地照片管理  
  
当前地图控件通过 Qt WebEngine 加载在线地图资源。  
  
MapLibre 版本虽然使用本地 JS/CSS 文件，但地图瓦片仍需要联网。  
  
因此它不是完整离线地图。  
  
不过本轮没有发现证据表明地图服务不可用会导致 SQLite 照片管理、鸟种识别和本地图库查询整体失效。  
  
建议保留当前本地优先架构，并确认：  
  
* 无网络时地图区域有明确提示。  
* 无网络时仍可通过鸟点列表查看和编辑鸟点。  
* 本地照片管理不等待地图加载完成。  
* 地图 API Key 错误不会阻断软件其他页面。  
  
此项作为体验验证，不登记为已确认缺陷。  
  
⸻  
  
四、本轮专项验证覆盖情况  
  
项目	覆盖情况  
WGS84/GCJ-02 转换	有  
境外坐标不偏移	有实现，建议补边界测试  
POI 坐标纠偏	有  
POI 同名复用	有  
POI 补充旧鸟点坐标	有  
地图选点建点	有  
GPS 自动归组	有实现  
Haversine 距离	有实现  
鸟点改名 Sidecar 同步	有  
鸟点删除 Sidecar 同步	有  
批量挂载分段	有  
520 张分批查询	有  
异常 GPS 范围验证	未见完整覆盖  
鸟点坐标清空	未覆盖  
Marker 名称 HTML 注入	未覆盖  
无网络时本地功能独立性	建议补充实机验证  
  
⸻  
  
五、本轮审查结论  
  
编号	优先级	问题	状态  
BT-MAP-001	P1	地图 Marker 使用 innerHTML 插入鸟点名称，存在脚本注入风险	源码确认  
BT-MAP-002	P2	编辑鸟点时无法清空已有经纬度	源码确认  
BT-MAP-003	P2	EXIF GPS 缺少坐标及度分秒范围验证	源码确认  
BT-MAP-DESIGN-001	待确认	地图联网失败时本地功能独立性	体验验证  
  
本轮没有修改源码，也没有执行 Windows 实机测试。  
  
第 11 轮结束。  
  
⸻  
  
六、下一轮建议  
  
第 12 轮：标签、作品集、收藏夹与批量管理工作流。  
  
重点检查：  
  
1. 标签创建、改名、删除后的照片关联。  
2. 批量打标签是否存在部分成功但界面报告失败。  
3. 标签与 Sidecar 的跨机器同步是否一致。  
4. 作品集的照片添加、移除、排序和封面逻辑。  
5. 删除作品集是否会误删照片或标签。  
6. 同一照片重复加入作品集是否会产生重复记录。  
7. 批量操作是否支持准确撤销。  
8. 标签、作品集和鸟种筛选之间是否存在状态冲突。  
  
继续不修改源码，全部审查完成后再统一交给开发智能体制定修复方案。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 12 轮：标签、作品集、收藏夹与批量管理工作流  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： 标签创建、删除、照片标签关联、Sidecar 同步、作品集创建删除、成员管理、作品集清单导入导出及 UI 操作。  
审查方式： 实际读取固定版本源码和专项验证脚本。未在 Windows 实机执行本轮测试。  
  
⸻  
  
一、本轮发现的问题  
  
BT-TAG-001：删除标签时没有标记关联照片的 Sidecar，旧标签可能在其他电脑重新出现  
  
优先级：P1  
  
问题性质：源码确认。  
  
1. 涉及源码  
  
app/db.py：  
  
* tag_delete()，第 665–669 行。  
* photo_tags_set()，第 677–697 行。  
  
app/core/sidecar.py：  
  
* build_entries()，自定义标签写入逻辑。  
* apply_entry()，标签回填逻辑。  
  
源码链接：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L665-L669  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L677-L697  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/core/sidecar.py  
  
2. 当前实现  
  
添加或修改照片标签时：  
  
photo_tags_set() 最后会调用：  
  
self._sidecar_touch(photo_ids=[photo_id])  
  
因此照片标签修改可以进入 Sidecar 同步队列。  
  
但是删除整个标签时：  
  
def tag_delete(self, tag_id: int):  
    self.conn.execute(  
        "DELETE FROM photo_tags WHERE tag_id=?", (tag_id,))  
    self.conn.execute("DELETE FROM tags WHERE id=?", (tag_id,))  
    self.conn.commit()  
  
没有标记受影响照片的 Sidecar。  
  
3. 为什么会产生数据不一致  
  
Sidecar 的 build_entries() 会把照片当前所有标签写入：  
  
{  
  "tags": ["标签A", "标签B"]  
}  
  
而 apply_entry() 的回填策略是：  
  
* 本地没有标签时，才从 Sidecar 回填。  
* 本地已经有标签时，优先保留本地编辑。  
  
假设：  
  
1. 电脑 A 的照片有标签「猛禽」。  
2. Sidecar 已经写入「猛禽」。  
3. 用户在电脑 A 删除整个「猛禽」标签。  
4. 数据库关联被删除，但没有触发 Sidecar 更新。  
5. 照片目录中的 Sidecar 仍保留旧标签。  
6. 电脑 B 以后导入这张照片时，本地没有标签，便可能把旧的「猛禽」重新回填。  
  
这与用户删除标签的意图相反。  
  
4. 修复建议  
  
建议：  
  
1. 删除标签前查询关联的全部 photo_id。  
2. 在删除标签和关联之后，对这些照片调用 _sidecar_touch(photo_ids=...)。  
3. 保持 Sidecar 的已有编辑优先原则。  
4. 不改变作品集不进入 Sidecar 的现有设计。  
  
如果关联照片很多，可以分批标记，避免一次构造过大的参数列表。  
  
5. 建议验证  
  
扩展 Sidecar 专项测试：  
  
* 创建标签并关联多张照片。  
* 先导出 Sidecar。  
* 删除整个标签。  
* 检查所有受影响照片的目录都被标记为 dirty。  
* 执行 flush。  
* 检查 Sidecar 中这些照片的 tags 已清空或字段不再存在。  
* 在另一份空标签数据库中导入，确认旧标签不会复活。  
* 同时检查未受影响照片的其他标签仍然保留。  
  
结论：正式版修复清单应包含此项。  
  
⸻  
  
BT-TAG-002：标签和作品集在点击「取消」之前就已经写入数据库，可能留下空项目  
  
优先级：P2  
  
问题性质：源码确认。  
  
1. 涉及源码  
  
app/ui/tag_pick_dialog.py：  
  
* _add_tag()，第 75–90 行。  
* _add_collection()，第 92–107 行。  
* _save()，第 109–125 行。  
  
链接：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/tag_pick_dialog.py  
  
2. 当前行为  
  
用户在「标签与作品集」对话框输入新标签名并按回车时：  
  
tid = self.lib.tag_create(name)  
  
会立即写入数据库并提交。  
  
输入新作品集名称时也一样：  
  
cid = self.lib.collection_create(name)  
  
同样立即提交。  
  
只有之后点击「保存」，才会执行照片与标签、作品集的关联调整。  
  
但是点击「取消」时：  
  
cancel.clicked.connect(self.reject)  
  
只是关闭对话框，没有撤销之前已经创建的标签和作品集。  
  
3. 用户可能遇到的情况  
  
例如：  
  
1. 用户打开照片的标签编辑窗口。  
2. 输入一个新标签「蓝喉蜂虎」。  
3. 按回车创建。  
4. 又改变主意。  
5. 点击取消。  
  
最后结果：  
  
* 当前照片没有保存这个标签关联；  
* 数据库却留下了一个空标签。  
  
作品集同样如此。  
  
这会逐渐积累用户没有真正确认过的空标签、空作品集。  
  
4. 修复建议  
  
建议采用对话框内暂存方式：  
  
* 新标签先显示在当前窗口，不立即持久化。  
* 新作品集也先暂存。  
* 点击保存时统一创建并关联。  
* 点击取消时直接丢弃临时内容。  
  
另一种方案是记录本次创建的项目，取消时仅删除仍然没有其他关联的项目。  
  
但暂存方式更清晰，也更不容易误删用户原有数据。  
  
5. 建议验证  
  
* 新建标签后取消，数据库不应留下空标签。  
* 新建作品集后取消，数据库不应留下空作品集。  
* 新建多个项目后保存，全部正确创建并关联。  
* 输入已有标签或作品集名称时，应正确复用已有项目。  
* 取消操作不能影响原本已经存在的标签和作品集。  
  
结论：建议修复，属于用户体验和数据整洁性问题。  
  
⸻  
  
二、本轮通过项  
  
1. 标签名称具有同名幂等机制  
  
tag_create() 使用 INSERT OR IGNORE。  
  
相同名称不会重复创建标签，而是返回已有标签 ID。  
  
这可以避免用户多次输入相同标签时产生重复项目。  
  
2. 照片标签采用差量更新  
  
photo_tags_set()：  
  
* 保留已经存在且仍然勾选的标签。  
* 新增缺少的关联。  
* 删除已经取消勾选的关联。  
* 不会每次都删除全部关联再重新插入。  
  
并在修改完成后触发 Sidecar 同步。  
  
3. 照片可以拥有多个标签  
  
photo_tags 是照片与标签之间的关联表。  
  
同一个标签可以关联多张照片，同一张照片也可以拥有多个标签。  
  
没有把标签错误地限制为一张照片只能选择一个。  
  
4. 标签和作品集的数据职责分开  
  
标签属于照片的可迁移标注数据。  
  
作品集属于图库内部的策展关系。  
  
Sidecar 注释明确说明作品集不跨机器同步，原因是多机同时修改作品集时冲突面较大。  
  
这个边界合理，建议保持。  
  
5. 删除作品集不会删除照片  
  
collection_delete()：  
  
* 删除作品集成员关系；  
* 删除作品集本身；  
* 不删除照片；  
* 不删除鸟种识别记录。  
  
专项验证 tools/verify_collections.py 也检查了删除作品集后照片和识别记录计数不变。  
  
6. 从作品集中移出照片只删除关联  
  
collection_set_photos() 采用差量更新。  
  
移出照片不会修改照片本身，也不会影响其他作品集中的关联。  
  
同一照片可以同时属于多个作品集。  
  
7. 作品集成员不会重复添加  
  
collection_set_photos() 使用：  
  
want = list(dict.fromkeys(photo_ids or []))  
  
先去重，再通过唯一关联和 INSERT OR IGNORE 保护数据库。  
  
重复加入不会产生重复成员。  
  
8. 作品集成员顺序得到保留  
  
collection_photos_of() 按：  
  
* sort_order  
* photo_id  
  
读取成员。  
  
新增成员从当前最大 sort_order 后面继续追加。  
  
作品集清单导出、导入也会保留成员顺序。  
  
9. 作品集重命名有空名和重名检查  
  
collection_rename()：  
  
* 拒绝空名称；  
* 拒绝与其他作品集重名；  
* 不会因为重命名而修改成员关联。  
  
10. 作品集封面选择符合摄影管理需求  
  
collection_cover() 优先使用：  
  
1. 人工标记档位；  
2. 美学评分；  
3. 主鸟置信度；  
4. 成员顺序。  
  
不会只用第一张照片作为封面。  
  
11. 「由保留更新作品集」是成员关系同步，不是照片删除  
  
collection_sync_from_pick()：  
  
* 把当前符合条件的照片加入作品集；  
* 移除不再符合条件的成员关系；  
* 不修改照片；  
* 不修改人工星级；  
* 不修改识别记录。  
  
这一设计把「保留」状态和「保留作品」集合关联起来，逻辑清晰。  
  
12. 作品集清单使用 file_hash，而不是数据库自增 ID  
  
这是一个很好的跨图库设计。  
  
不同电脑上的照片 ID 不同，但相同照片可以通过文件 Hash 匹配。  
  
导入时：  
  
* 本地存在的照片建立关联；  
* 缺失照片计入 missing；  
* 不会为了导入作品集而自动复制或重新导入照片。  
  
13. 作品集清单导入支持事务回滚  
  
collections_import_json()：  
  
* 检查 format；  
* 检查 version；  
* 检查集合结构；  
* 检查成员数据类型；  
* 导入过程中出现异常时执行 rollback。  
  
不会留下半截导入结果。  
  
tools/verify_collections_io.py 覆盖了中途失败回滚。  
  
14. 同名作品集导入有冲突处理  
  
如果本地已有同名作品集，会依次创建：  
  
* 名称（导入）  
* 名称（导入 2）  
* 名称（导入 3）  
  
不会覆盖原作品集。  
  
15. 作品集页面具有完整的列表和详情模式  
  
CollectionsPage 支持：  
  
* 作品集卡片；  
* 空状态提示；  
* 查看成员照片；  
* 选择成员；  
* 批量移出；  
* 跳转时间线筛选；  
* PDF 画册导出；  
* 原图导出；  
* 清单导入导出。  
  
相比单纯的作品集创建功能，这已经形成较完整的管理工作流。  
  
⸻  
  
三、本轮专项验证覆盖情况  
  
项目	当前覆盖情况  
标签同名幂等	有实现  
标签差量更新	有实现  
标签 Sidecar 写入	有实现  
删除标签后 Sidecar 同步	未实现  
取消新建标签	未覆盖  
取消新建作品集	未覆盖  
作品集同名冲突	有  
作品集成员去重	有  
作品集成员顺序	有  
删除作品集不删除照片	有  
移出成员不删除照片	有  
作品集封面	有  
作品集时间与鸟种统计	有  
清单 Hash 匹配	有  
缺失照片计数	有  
清单导入中途回滚	有  
清单导入同名冲突	有  
作品集页面列表/详情	有  
  
现有验证脚本：  
  
* tools/verify_collections.py  
* tools/verify_collections_io.py  
  
注意：本轮读取了测试源码，但没有实际运行这些脚本。  
  
⸻  
  
四、本轮审查结论  
  
编号	优先级	问题	状态  
BT-TAG-001	P1	删除标签没有标记关联照片 Sidecar，可能导致标签重新出现	源码确认  
BT-TAG-002	P2	对话框取消后可能留下刚创建的空标签或空作品集	源码确认  
  
本轮没有修改源码，也没有执行 Windows 实机测试。  
  
第 12 轮结束。  
  
⸻  
  
五、下一轮建议  
  
第 13 轮：时间线、筛选器、排序、分页与大型图库交互。  
  
重点检查：  
  
1. 时间线日期分组是否准确。  
2. 多条件筛选组合是否有逻辑冲突。  
3. 鸟种、标签、作品集、评分、选片状态筛选是否一致。  
4. 排序切换后选择状态是否丢失。  
5. 分页、虚拟滚动和缩略图加载是否存在重复任务。  
6. 后台扫描或数据库更新时，时间线是否可能显示过期数据。  
7. 批量选择跨页时是否正确。  
8. 用户执行删除、重链接、移动后当前视图是否正确刷新。  
  
特别注意：用户已经完成 5 万张图库实际测试并确认没有一般性能问题，本轮不会重新质疑这一点，只寻找新的代码证据和边界问题。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 13 轮：时间线、筛选器、排序、分页与大型图库交互  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： 时间线数据签名、六维筛选、鸟种筛选、排序与分组、多选、全选、日期选择、虚拟网格、缩略图缓存和后台文件状态扫描。  
审查方式： 实际读取固定版本源码及相关专项验证脚本。未在 Windows 实机执行本轮测试。  
  
⸻  
  
一、本轮发现的问题  
  
BT-TL-001：标签和作品集关系变化没有纳入时间线数据签名，可能导致刷新被跳过  
  
优先级：P2  
  
问题性质：源码确认。  
  
1. 涉及源码  
  
app/ui/timeline/__init__.py  
  
* _data_sig()：第 265–280 行。  
* refresh()：第 301 行起。  
* 标签和作品集筛选：第 375–397 行附近。  
  
app/ui/timeline/filters.py  
  
* _refresh_tag_filter()。  
* _refresh_col_filter()。  
  
链接：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/init.py#L265-L280  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/init.py#L301-L397  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/filters.py  
  
2. 当前实现  
  
时间线通过 _data_sig() 判断图库是否发生变化。  
  
目前签名包含：  
  
* 照片数量；  
* 照片路径总长度；  
* 鸟种记录数量；  
* 鸟种记录最大 ID；  
* 置信度汇总；  
* 连拍组数量；  
* 星级和选片状态汇总；  
* 当前日期；  
* 连拍折叠状态。  
  
但没有包含：  
  
* tags；  
* photo_tags；  
* collections；  
* collection_photos。  
  
而 refresh() 一开始就执行：  
  
if not force and self._tl_sig == self._data_sig():  
    return  
  
这意味着标签和作品集关系变化本身不会使数据签名发生变化。  
  
3. 具体用户场景  
  
例如：  
  
1. 用户打开时间线。  
2. 选择某个作品集筛选。  
3. 通过其他界面或时间线操作，向作品集添加照片。  
4. 应用发出 library_changed。  
5. MainWindow 调用当前可见页面的 refresh()。  
6. _data_sig() 检测不到标签或作品集关系变化。  
7. refresh() 直接返回。  
  
可能造成：  
  
* 作品集筛选数量仍显示旧数字；  
* 当前筛选结果仍是旧照片集合；  
* 新增照片没有出现在当前作品集筛选结果中；  
* 删除标签或修改照片标签后，下拉项目和数量没有及时更新。  
  
即使用户离开页面再切回来，只要没有强制刷新，仍可能遇到同样的问题。  
  
4. 修复建议  
  
建议把标签和作品集关系变化纳入数据签名。  
  
可以采用轻量级方式：  
  
* tags 数量与最大 ID；  
* photo_tags 关联数量及适当的变化标记；  
* collections 数量与最大 ID；  
* collection_photos 关联数量及适当的变化标记。  
  
更稳妥的方式是维护一个图库级的标签/作品集数据版本号，每次关联发生变化时递增，时间线签名读取该版本号。  
  
不建议为此每次刷新都执行完整的关联表明细扫描。  
  
5. 建议验证  
  
新增专项验证：  
  
1. 打开时间线，记录标签筛选数量。  
2. 在其他界面新建标签并关联照片。  
3. 发出 library_changed。  
4. 确认时间线筛选下拉及时更新。  
5. 删除标签，再确认下拉更新。  
6. 打开某个作品集筛选。  
7. 添加照片后确认照片及时出现。  
8. 移出照片后确认照片及时消失。  
9. 切换页面再返回，确认不会继续显示旧结果。  
10. 确认无标签、作品集变化时，原有数据签名优化仍然有效。  
  
结论：建议纳入正式修复清单。  
  
⸻  
  
二、需要产品语义确认的行为  
  
BT-TL-DESIGN-001：切换筛选条件后，之前选中的隐藏照片是否应该继续保留在多选集合中？  
  
状态：设计待确认，不登记为确定缺陷。  
  
当前源码行为  
  
TimelinePage 使用：  
  
self._selected: set[int] = set()  
  
保存多选集合。  
  
筛选变化时，refresh() 会重新计算：  
  
* _visible_ids  
* _visible_order  
  
但没有统一清空 _selected。  
  
同时，批量打星、选片、隔离、移除等操作读取的是：  
  
sorted(self._selected)  
  
而不是只读取当前 _visible_ids。  
  
也就是说，用户先选中一批照片，再改变筛选条件，之前选中的照片可能继续留在多选集合中。  
  
源码中还有一处专门处理这种情况：  
  
_all_selected() 会在筛选生效时，只用当前可见照片判断是否全选；而 _select_all() 会在需要全选时用当前可见集合替换之前的旧选择。  
  
需要确认的产品语义  
  
这里有两种合理设计：  
  
方案 A：跨筛选保留选择  
  
优点：用户可以分多次筛选，逐步积累一个跨条件的批量处理集合。  
  
风险：当前画面看不到的照片也可能被批量修改。  
  
方案 B：筛选改变时清空旧选择  
  
优点：批量操作范围始终与当前画面一致，不容易误操作。  
  
缺点：用户无法通过多个筛选条件分批积累选择。  
  
我不建议在没有明确产品决定之前直接改变现有行为。  
  
建议至少让界面清晰显示当前选择总数，并让用户能查看选择是否包含当前筛选范围之外的照片。  
  
⸻  
  
三、本轮通过项  
  
1. 六维筛选采用交集逻辑  
  
当前支持：  
  
* 星级；  
* 选片状态；  
* 标签；  
* 作品集；  
* 鸟点；  
* 识别置信度。  
  
各条件逐层过滤，多个条件同时生效时取交集。  
  
例如：  
  
「五星以上 + 保留 + 某标签 + 某作品集」  
  
只有同时满足条件的照片才会留下。  
  
2. 鸟种筛选与日期树范围联动  
  
鸟种胶囊并不是始终筛选整个图库。  
  
用户点击年、月或日节点后，鸟种筛选限定在当前范围内。  
  
这与胶囊显示的照片数量保持一致。  
  
3. 未评星、未标记、无识别有独立语义  
  
没有简单地把空值混为一类。  
  
例如：  
  
* 未评星；  
* 未标记；  
* 无识别记录；  
  
分别由各自的筛选条件处理。  
  
4. 鸟点筛选使用准确的 itemData  
  
没有再从下拉显示文本中拆解鸟点名称。  
  
对于名称中包含括号或其他特殊字符的鸟点，筛选更加可靠。  
  
5. 筛选状态跨重启保存  
  
tl_filters 记录语义值，而不是单纯保存下拉框序号。  
  
恢复时找不到原标签、作品集或鸟点，就回退到全部。  
  
这种处理比直接恢复旧序号更稳健。  
  
6. 筛选条件有独立清除胶囊  
  
用户可以：  
  
* 清除单项筛选；  
* 清除全部筛选。  
  
清除全部时先阻断下拉信号，再统一刷新，避免连续触发多次重建。  
  
7. 筛选生效时全选范围收窄  
  
这是非常重要的安全设计。  
  
筛选生效后，全选只针对当前筛选结果，而不是整个图库。  
  
避免用户筛选出一小批照片，却意外对整个图库执行批量拒绝等操作。  
  
8. 连拍折叠不破坏全选和范围选择的数据口径  
  
_visible_ids 和 _visible_order 在连拍折叠之前生成。  
  
因此：  
  
* 全选可以覆盖组内全部照片；  
* 日期范围选择可以覆盖组内全部照片；  
* Shift 范围选择有稳定的显示顺序。  
  
折叠仅影响视觉展示，不改变照片集合本身。  
  
9. 日期选择支持追加与替换  
  
日期选择对话框支持：  
  
* 选择起止日期；  
* 替换当前选择；  
* 追加到当前选择；  
* 取消而不改变选择。  
  
专项脚本 tools/verify_timeline_select.py 对这些行为有覆盖。  
  
10. Shift 范围选择按当前显示顺序工作  
  
不是简单按数据库 ID 排序。  
  
通过 _order_ids 获取当前显示顺序，再选中锚点之间的照片。  
  
11. 虚拟网格采用视口附近物化  
  
_blocks 保存分组和行信息，只有视口附近的网格项才真正创建。  
  
滚动时按可见范围物化，而不是一次性创建所有照片控件。  
  
12. 缩略图内存缓存采用 LRU  
  
当前设置：  
  
* 最近使用优先；  
* 缓存上限 1500 张；  
* 网格尺寸档位变化时清理缓存；  
* 命中时更新 LRU 顺序。  
  
避免浏览大量照片后，所有缩略图永久留在内存。  
  
13. 缩略图生成转入后台线程  
  
缓存缺失时先显示占位，再由后台线程生成。  
  
不会因为滚动到尚未生成缩略图的区域，就逐张同步解码原图。  
  
14. 后台缩略图任务有去重和退出收尾  
  
页面维护：  
  
* _thumb_pending；  
* _thumb_waiting；  
* _thumb_failed；  
* 页面独立线程池。  
  
应用退出时会设置停止标记、清理排队任务并等待正在运行的任务收尾。  
  
15. 原图文件状态扫描与缩略图任务分离  
  
文件状态扫描使用独立单线程池。  
  
不会因为一次全库文件状态检查，把缩略图生成任务堵在后面。  
  
扫描完成后只有发现状态变化才触发重画。  
  
16. 隐藏页面不会无意义地执行全部刷新  
  
MainWindow._refresh_pages() 主要刷新当前可见页面。  
  
导入或识别运行时还会跳过部分重型页面，避免数据库竞争和界面卡顿。  
  
这套刷新调度值得保留。  
  
⸻  
  
四、本轮专项验证覆盖情况  
  
验证项目	当前情况  
鸟种胶囊和日期范围	有专项脚本  
鸟种墙折叠和展开	有专项脚本  
日期选择	有专项脚本  
Shift 范围选择	有专项脚本  
多选与全选	有专项脚本  
时间线树节点切换	有专项脚本  
虚拟网格	有专项脚本  
缩略图视口加载	有实现  
LRU 缓存	有实现  
筛选状态跨重启	有实现  
标签变更后数据签名刷新	缺少覆盖  
作品集成员变更后数据签名刷新	缺少覆盖  
筛选切换时隐藏选择的批量操作范围	缺少明确产品验证  
  
本轮读取了相关专项脚本，没有实际执行。  
  
⸻  
  
五、本轮审查结论  
  
编号	优先级	问题	状态  
BT-TL-001	P2	标签和作品集关联变化没有纳入数据签名，可能跳过刷新	源码确认  
BT-TL-DESIGN-001	待确认	切换筛选条件后是否保留隐藏照片的选择	设计待确认  
  
本轮没有修改源码，也没有进行 Windows 实机测试。  
  
第 13 轮结束。  
  
⸻  
  
六、下一轮建议  
  
第 14 轮：照片查看器、对比模式、快捷操作与照片编辑状态同步。  
  
重点检查：  
  
1. 查看器上一张、下一张的顺序是否与时间线一致。  
2. 筛选条件下打开查看器，是否只浏览当前结果。  
3. 评分和选片状态修改后，各页面是否及时同步。  
4. 人工确认鸟种后，查看器和时间线是否显示一致。  
5. 查看器关闭后是否正确恢复原滚动位置。  
6. 对比模式下删除、移除、评分、切换照片是否安全。  
7. 快捷键是否会在不合适的输入状态下误触发。  
8. 照片离线、损坏、无法解码时是否有可靠反馈。  
  
仍然只审查，不提前让开发智能体修复。  
  
BirdTrace v1.0.0-test13 源码审查记录 — 第 14 轮：照片查看器、对比模式、快捷操作与照片编辑状态同步  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： 照片查看器、前后导航、评分、选片状态、备注、鸟种人工确认、对比模式、快捷键、照片删除与状态刷新。  
审查方式： 实际读取固定版本源码及查看器专项验证脚本。未在 Windows 实机执行本轮测试。  
  
⸻  
  
一、本轮发现的问题  
  
BT-CMP-001：对比模式打星或修改选片状态后，没有重新计算推荐排序  
  
优先级：P2  
  
问题性质：源码确认。  
  
1. 涉及源码  
  
app/ui/compare_dialog.py  
  
* _recommend()：第 133–159 行附近。  
* _rate()：第 201–208 行附近。  
* _pick()：第 211–218 行附近。  
* _render()：第 247 行起。  
  
链接：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/compare_dialog.py#L133-L159  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/compare_dialog.py#L201-L218  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/compare_dialog.py#L247-L261  
  
2. 当前实现  
  
对比模式推荐排序使用：  
  
scored = sorted(  
    self.frames,  
    key=lambda f: (  
        -mark_tier(f.get("rating"), f.get("pick")),  
        -f["score"]  
    )  
)  
  
也就是说，排序考虑：  
  
* 人工评分；  
* 人工选片状态；  
* AI 美学分；  
* 识别置信度。  
  
这套优先级设计本身合理：人工决定应优先于 AI 推荐。  
  
但问题出在评分和选片操作之后。  
  
_rate()：  
  
rating_sync.set_rating(self.lib, [f["id"]], n)  
f["rating"] = n  
self._render()  
  
_pick()：  
  
self.lib.set_pick([f["id"]], pick)  
f["pick"] = pick  
self._render()  
  
两者都只是修改当前 frames 中的字典，再重新绘制界面。  
  
没有重新调用 _recommend(self.mode)。  
  
3. 用户实际会遇到什么  
  
假设连拍组有三张照片：  
  
* A：原本推荐排序第二；  
* B：原本推荐排序第一；  
* C：原本推荐排序第三。  
  
用户在 A 格给 A 打了五星。  
  
此时人工评分已经写入数据库，A 的 rating 也已经在内存中更新。  
  
但右侧 B 格的推荐列表仍然沿用之前的排序。  
  
于是可能出现：  
  
* A 已经成为人工五星照片；  
* 推荐区域仍然显示原来排名第一的 B；  
* 推荐排序没有反映刚刚完成的人工决定。  
  
修改保留、待定、拒绝状态也存在相同问题。  
  
这会使推荐区的显示与当前人工标记不一致。  
  
4. 修复建议  
  
打星或修改选片状态后：  
  
1. 写入数据库。  
2. 更新当前帧数据。  
3. 重新执行 _recommend(self.mode)。  
4. 更新 ranked 和 rec_state。  
5. 保留用户当前浏览的 A 格照片。  
6. 尽可能保持 B 格当前照片；如果其排名变化，再按明确的产品规则处理。  
  
特别注意：不能只重新排序而不处理 b_idx，否则原本显示的推荐照片可能突然跳到另一个位置。  
  
5. 建议验证  
  
构造至少三张连拍照片：  
  
* 一张原本高美学、无人工评分；  
* 一张原本低美学、人工五星；  
* 一张人工拒绝。  
  
分别执行：  
  
1. 在 A 格给照片打五星。  
2. 检查 B 格推荐是否重新排序。  
3. 把照片从待定改为保留。  
4. 检查排序是否变化。  
5. 把照片改为拒绝。  
6. 检查排序是否变化。  
7. 切换稳妥、辅助、宽松三种模式。  
8. 检查人工标记优先级是否始终生效。  
  
结论：建议纳入正式修复清单。  
  
⸻  
  
BT-CMP-002：对比模式没有处理离线或丢失照片，可能显示空白画面  
  
优先级：P2  
  
问题性质：源码确认。  
  
1. 涉及源码  
  
app/ui/compare_dialog.py  
  
* _load_frames()：第 133–177 行附近。  
* _render()：第 247–250 行。  
  
链接：  
  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/compare_dialog.py#L133-L177  
* https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/compare_dialog.py#L247-L250  
  
2. 当前实现  
  
对比模式从数据库读取照片路径：  
  
SELECT p.path, p.aesthetic, p.rating, p.pick ...  
FROM photos p WHERE p.id=?  
  
然后直接：  
  
self.views[0].set_image(af["path"] if af else "")  
self.views[1].set_image(bf["path"] if bf else "")  
  
没有检查：  
  
* 文件是否存在；  
* 所在磁盘是否离线；  
* 文件是否已经被移动；  
* QPixmap 是否成功解码。  
  
普通 PhotoViewer._load() 则专门区分了：  
  
* 原图离线；  
* 原始照片文件不存在。  
  
并提供明确说明。  
  
因此两个查看入口的异常处理不一致。  
  
3. 用户实际会遇到什么  
  
假设某个连拍组有五张照片，其中一张原图所在硬盘没有接入。  
  
用户从普通查看器打开组内对比：  
  
* A 格可能正常显示；  
* B 格如果正好选中离线照片，就可能是一块空白区域。  
  
用户无法直接判断这是：  
  
* 照片本身不存在；  
* 硬盘离线；  
* 文件解码失败；  
* 还是对比功能发生故障。  
  
这不符合普通查看器已经建立的明确错误反馈标准。  
  
4. 修复建议  
  
建议对比模式复用普通查看器的离线判断逻辑：  
  
* 文件存在并且可解码：正常显示；  
* 所在磁盘离线：显示离线说明；  
* 文件不存在：显示缺失说明；  
* 文件存在但解码失败：显示解码失败说明。  
  
不应因为一张照片不可读，就让整个对比窗口失效。  
  
5. 建议验证  
  
* 两张照片都正常。  
* A 正常、B 离线。  
* A 正常、B 文件已删除。  
* A 正常、B 文件损坏。  
* 恢复硬盘后重新打开对比。  
* 检查窗口能否继续正常切换、评分和选片。  
  
结论：建议修复，保持普通查看器和组内对比一致的错误反馈。  
  
⸻  
  
二、本轮通过项  
  
1. 查看器浏览范围由传入的照片 ID 列表决定  
  
PhotoViewer 使用：  
  
self.ids = ids  
  
并从打开时指定的 photo_id 定位索引。  
  
上一张、下一张只在这份 ID 列表中移动。  
  
时间线打开查看器时传入当前的照片 ID 列表，因此不会主动扩展到整个图库。  
  
2. 前后导航有边界保护  
  
_prev() 和 _next() 检查索引范围，不会因为连续按方向键而越界。  
  
3. 查看器关闭后会刷新时间线  
  
时间线 _open()：  
  
dlg.exec()  
self.refresh()  
  
关闭查看器后重新检查时间线。  
  
4. 评分经过统一入口  
  
普通查看器和对比模式都通过 rating_sync.set_rating() 修改评分。  
  
不会在两个界面里各自维护不同的评分写入逻辑。  
  
5. 人工选片状态直接写入数据库  
  
_pick() 使用 lib.set_pick()。  
  
人工标记和 AI 美学分相互独立。  
  
6. 备注编辑有照片 ID 保护  
  
_note_started() 记录开始编辑时的照片 ID。  
  
_note_commit() 检查当前照片 ID 是否仍然一致。  
  
这避免了切换照片后，把上一张照片的备注错误写入下一张照片。  
  
7. 对比模式修改后会重新加载普通查看器  
  
PhotoViewer._compare_group()：  
  
dlg.exec()  
self._load()  
  
因此对比窗口关闭后，普通查看器会重新读取当前照片详情，评分和选片状态不会长期停留在旧数据上。  
  
8. 人工确认鸟种使用数据库统一入口  
  
_confirm() 调用：  
  
self.lib.set_confirmed(record_id, code)  
  
之后重新读取照片识别记录，并发出 library_changed。  
  
9. 主鸟切换有统一入口  
  
_set_main() 使用 set_main_record()，重新读取记录后刷新识别展示。  
  
10. 删除照片不会删除原始文件  
  
查看器的「从鸟迹移除」明确调用 remove_photo()。  
  
用户确认后，从当前浏览 ID 列表移除该照片，再选择下一张或上一张继续浏览。  
  
原始照片文件不会被删除。  
  
11. 删除最后一张照片时会正确关闭查看器  
  
如果删除后 ids 为空，调用 reject() 关闭对话框。  
  
不会继续访问空列表。  
  
12. 视频在切换和关闭时停止播放  
  
切换到非视频照片时调用 _video_stop()。  
  
对话框关闭时也停止播放器并清除媒体源。  
  
13. 缩放与窗口自适应已有专项验证  
  
tools/verify_viewer.py 覆盖：  
  
* 首次打开自动适配；  
* 窗口缩小和放大；  
* 手动缩放后不抢视角；  
* 双击恢复适配；  
* 窗口最小化、最大化按钮；  
* 鸟种候选下拉框；  
* 老数据库视图迁移。  
  
本轮只读取脚本，没有实际执行。  
  
14. 对比模式的人工决策优先级正确  
  
mark_tier() 在排序中优先于 AI 美学与置信度乘积。  
  
这符合 BirdTrace 的核心原则：  
  
人工确认优先于 AI 推荐。  
  
15. 对比推荐不会自动修改照片标注  
  
推荐仅用于排序和辅助展示。  
  
真正的打星和保留、待定、拒绝状态由用户操作触发。  
  
这一边界正确，应当保持。  
  
⸻  
  
三、本轮专项验证覆盖情况  
  
项目	当前情况  
查看器首次打开适配	有专项脚本  
窗口大小变化	有专项脚本  
手动缩放与双击复位	有专项脚本  
鸟种候选切换	有专项脚本  
查看器评分	有实现  
查看器选片状态	有实现  
备注编辑照片 ID 保护	有实现  
查看器前后导航	有实现  
查看器删除照片	有实现  
对比模式评分和选片	有实现  
修改标记后推荐重新排序	未实现  
对比模式离线提示	未实现  
对比模式损坏图像提示	未实现  
查看器和对比模式完整交互回归	未发现独立完整专项脚本  
  
⸻  
  
四、本轮审查结论  
  
编号	优先级	问题	状态  
BT-CMP-001	P2	对比模式打星或修改选片状态后没有重新计算推荐排序	源码确认  
BT-CMP-002	P2	对比模式没有处理离线、丢失或无法解码的照片	源码确认  
  
本轮没有修改源码，也没有执行 Windows 实机测试。  
  
第 14 轮结束。  
  
⸻  
  
五、下一轮建议  
  
第 15 轮：识别复核页面、人工改判、鸟种数据维护与识别结果展示的一致性。  
  
重点检查：  
  
1. 待复核页面和查看器的人工确认是否使用同一套数据规则。  
2. 人工改判后主鸟、鸟种统计和时间线是否一致。  
3. 鸟种名称、学名、分类更新后旧记录是否正常展示。  
4. 删除或停用鸟种后照片识别记录是否受到影响。  
5. top5 候选、置信度、人工确认和识别来源是否正确区分。  
6. 批量确认时是否可能出现部分写入。  
7. 鸟种数据库更新是否会覆盖用户人工改判。  
8. 识别结果为空、异常或不完整时是否有可靠处理。  
  
继续保持只审查、不提前修复。  
BirdTrace v1.0.0-test13 源码审查记录 — 第 15 轮：识别复核、人工改判与鸟种数据一致性  
  
审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查范围： 待复核页面、人工确认、鸟种改判、批量标注、鸟种库、识别记录生命周期、Sidecar 同步。  
审查方式： 实际读取固定版本源码和相关验证脚本；未在 Windows 实机执行本轮测试。  
  
⸻  
  
一、本轮发现的问题  
  
BT-REV-001：未识别照片的批量人工标注不是一个原子操作  
  
优先级：P2  
  
问题性质：源码确认的事务边界风险。  
  
1. 涉及源码  
  
app/ui/species_page.py  
  
_batch_annotate()：第 979 行附近。  
  
链接：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/species_page.py#L979-L1005  
  
app/db.py  
  
add_manual_record()：第 1328 行附近。  
  
链接：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/db.py#L1328-L1340  
  
2. 当前实现  
  
批量标注入口大致执行：  
  
for pid in ids:  
    self.lib.add_manual_record(pid, code)  
  
而 add_manual_record() 每处理一张照片就会：  
  
self.conn.commit()  
self._sidecar_touch(photo_ids=[photo_id])  
  
因此，批量操作实际上由多次独立提交组成。  
  
3. 潜在后果  
  
例如用户选择了 100 张未识别照片，准备统一标注为某个鸟种。  
  
如果执行到第 60 张时发生异常：  
  
* 前 59 张已经提交；  
* 后面的照片没有完成；  
* 前面已经提交的记录不会因为后续异常自动回滚；  
* 界面没有针对整批操作提供明确的完成数量或失败清单。  
  
用户可能误以为整批已经完成，实际却只有一部分照片获得人工标注。  
  
这不是说正常情况下必然发生，而是当前实现没有提供整批操作的原子性保障。  
  
4. 修复建议  
  
建议将批量标注改为数据库层面的统一批量方法：  
  
1. 先验证所有照片 ID 和目标鸟种代码。  
2. 开启一个事务。  
3. 批量插入人工记录。  
4. 全部成功后统一提交。  
5. 任意一张失败则回滚整批数据库修改。  
6. 提交成功后统一标记相关照片的 Sidecar 待同步状态。  
7. UI 明确显示成功数量和失败原因。  
  
注意：数据库事务与 Sidecar 文件写入不是同一个事务。Sidecar 应继续采用已有的脏标记和后续同步机制，不要为了追求表面上的原子性而把文件写入混入 SQLite 事务。  
  
5. 建议验证  
  
构造 10 张未识别照片：  
  
* 正常批量标注 10 张，检查记录数量。  
* 模拟第 5 张插入失败，检查数据库是否全部回滚。  
* 检查失败后 10 张照片是否仍然保持原来的未识别状态。  
* 检查成功后 Sidecar 是否覆盖全部相关照片。  
* 再次执行同一批操作，检查是否出现重复标注。  
  
结论：建议纳入修复清单。  
  
⸻  
  
二、本轮通过项  
  
1. 待复核队列的业务条件明确  
  
app/db.py 的 review_queue()：  
  
WHERE v.reviewed=0  
  AND v.confirmed_code IS NULL  
  AND (v.confidence < 0.5 OR v.source='whole')  
  
覆盖低置信度记录和整图推断记录，并且不局限于 rank=1。  
  
这符合多鸟照片中次要鸟种也需要人工复核的产品要求。  
  
2. 人工确认与 AI 原始结果分离  
  
set_confirmed() 只更新：  
  
* confirmed_code  
* reviewed  
  
不会覆盖原始 species_code、置信度和候选数据。  
  
v_records 通过：  
  
COALESCE(r.confirmed_code, r.species_code)  
  
计算生效鸟种。  
  
因此，人工改判后：  
  
* 原始 AI 结果仍然保留；  
* 人工确认结果成为统计使用的生效鸟种；  
* 原始识别信息仍可追溯。  
  
这是正确的数据设计。  
  
3. 人工改判不会直接改写 AI 原始鸟种  
  
set_species_batch() 使用 confirmed_code 保存目标鸟种。  
  
原始 species_code 保留。  
  
多鸟照片中只修改符合来源条件的记录，不会直接覆盖同一照片的其他鸟种记录。  
  
4. 批量改判与批量标注的事务策略不同  
  
set_species_batch() 在循环中执行更新，最后统一提交。  
  
这一点比 _batch_annotate() 每张照片单独调用 add_manual_record() 更合理。  
  
建议保留这种数据库层统一处理方式。  
  
5. 待复核页面的候选来源合理  
  
每条记录提供：  
  
* 原识别鸟种；  
* top5 候选；  
* 最近人工确认过的鸟种。  
  
候选鸟种通过 species_info() 查询，找不到的候选不会直接显示为有效选项。  
  
第一项是保持原鸟种，避免用户必须重新选择才能确认。  
  
6. 人工确认后会从待复核列表消失  
  
确认后：  
  
* 数据库写入人工确认；  
* 从当前待复核列表移除对应记录；  
* 当前行重新定位；  
* 发出 library_changed 信号。  
  
不会要求每确认一张都重新构建整个页面。  
  
7. 多鸟照片的「不是鸟」处理有区分  
  
当照片有多条识别记录时：  
  
* 删除当前低置信记录；  
* 保留其他鸟种；  
* 不把整张照片错误地标记为无鸟。  
  
只有单条记录的照片才进入整张照片的「未识别」状态。  
  
这项语义处理正确。  
  
8. 手工标注与自动识别结果分离  
  
add_manual_record() 写入：  
  
* source='manual'  
* reviewed=1  
* confirmed_code=目标鸟种  
  
人工标注不会伪装成普通自动识别结果。  
  
9. 鸟种统计使用生效鸟种  
  
species_overview()、photos_of_species()、lifers() 等查询使用 v_records.eff_code。  
  
人工改判后，鸟种库、照片归属、首见时间等统计能够沿着统一的数据视图更新。  
  
10. 鸟种选择器支持多种搜索方式  
  
SpeciesPickDialog 支持：  
  
* 中文名；  
* 拼音全拼；  
* 拼音首字母；  
* 学名；  
* 英文名。  
  
列表选择、双击确认和确定按钮均有对应逻辑。  
  
11. 鸟种库的筛选签名包含评分和选片状态  
  
species_page.py 的 _data_sig() 已经把照片评分和选片状态纳入签名。  
  
因此，查看器或时间线修改评分、保留、待定、拒绝后，鸟种详情的照片网格和精选封面不会仅因为鸟种记录数量不变而跳过刷新。  
  
12. Sidecar 回填对人工确认有保护  
  
app/core/sidecar.py：  
  
* 本地存在人工编辑时，不用 Sidecar 自动记录覆盖；  
* 回填时检查鸟种代码是否存在；  
* 对重复 rank 进行去重和重新编号；  
* 不会将无效鸟种代码直接写入记录。  
  
这与 SQLite 作为工作数据源、Sidecar 作为跨机器同步镜像的设计相符。  
  
13. 鸟种图鉴与识别记录分离  
  
app/core/birddex.py 通过学名索引读取独立图鉴资料。  
  
图鉴正文没有被混入识别记录表，也没有让图鉴内容成为照片识别结果的来源。  
  
这种分层是合理的。  
  
⸻  
  
三、需要留意但暂不登记为缺陷的事项  
  
BT-REV-DESIGN-001：人工改判是否应该提供批量撤销？  
  
当前批量改判会写入 confirmed_code，但没有看到与之配套的整批撤销历史记录机制。  
  
这不一定是缺陷：现有设计可能依赖逐张重新改判。  
  
建议产品层确认：  
  
* 是否需要批量撤销最近一次改判；  
* 是否需要保留改判前后的鸟种代码；  
* 是否需要操作历史。  
  
没有明确需求前，不建议为了增加撤销功能而引入复杂的新数据模型。  
  
BT-REV-DESIGN-002：鸟种分类更新后的历史记录展示策略  
  
当前识别记录保存鸟种代码，名称从 species 表动态读取。  
  
这意味着同一鸟种的中文名、英文名或分类信息更新后，历史照片也会显示更新后的资料。  
  
这对名录修订和中文名纠错有好处，但也意味着历史界面不是严格的时间点快照。  
  
建议确认：BirdTrace 是否希望始终显示当前鸟种名录，而不是拍摄当年的分类名称。  
  
目前没有足够理由改变现有设计。  
  
⸻  
  
四、本轮专项验证情况  
  
验证项目	当前情况  
待复核键盘上下移动	有专项脚本  
数字键选择 top5 候选	有专项脚本  
回车确认	有专项脚本  
确认后定位下一行	有专项脚本  
最后一行确认后的定位	有专项脚本  
输入框焦点保护	有专项脚本  
行内按钮回车保护	有专项脚本  
多鸟记录删除和 rank 重排	有专项脚本  
手工标注后不自动重识别	有专项脚本  
鸟种库同步	有专项脚本  
批量人工标注事务回滚	本轮未发现专项覆盖  
批量改判异常回滚	本轮未执行  
Sidecar 跨机器实际往返	本轮未执行  
  
相关脚本：  
  
* tools/verify_review_keys.py  
* tools/verify_multibird.py  
  
本轮只检查了脚本内容，没有执行脚本。  
  
⸻  
  
五、本轮审查结论  
  
编号	优先级	问题	状态  
BT-REV-001	P2	未识别照片批量人工标注不是原子操作	源码确认  
BT-REV-DESIGN-001	—	批量改判是否需要撤销能力	待确认  
BT-REV-DESIGN-002	—	历史鸟种名称是否采用当前名录	待确认  
  
本轮没有发现人工确认覆盖 AI 原始鸟种、鸟种统计使用错误字段或 Sidecar 无条件覆盖本地人工编辑等新问题。  
  
第 15 轮结束。  
  
⸻  
  
六、下一轮建议  
  
第 16 轮：鸟种详情页、鸟种照片墙、批量改判与生涯统计的跨页面一致性。  
  
重点检查：  
  
1. 鸟种详情照片墙是否与时间线使用一致的生效鸟种。  
2. 多鸟照片在不同鸟种详情中是否正确重复出现。  
3. 人工改判后原鸟种和目标鸟种的照片数量是否同步变化。  
4. 鸟种详情的星级、选片筛选是否与时间线一致。  
5. 批量改判后首见时间、首见照片和生涯编号是否正确。  
6. 删除照片或删除单条鸟种记录后，统计是否正确回退。  
7. 鸟种详情中的照片打开查看器后，返回位置是否保持。  
8. 大量照片的鸟种详情页是否存在重复查询或不必要的全量重建。  
  
继续只审查，不提前修复。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 16 轮：鸟种详情页、照片墙、批量改判与生涯统计跨页面一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库源码静态审查  
审查视角： 普通用户体验 + Python / SQLite / PySide6 代码审查  
本轮结论： 发现 2 个新问题，1 个待确认的交互设计问题。  
  
⸻  
  
一、本轮发现的问题  
  
BT-SP-001：鸟种库的数据签名没有包含人工确认后的生效鸟种，可能导致鸟种列表长期显示旧数据  
  
严重程度：P2  
  
涉及文件：  
  
* app/ui/species_page.py：第 374–389 行  
* app/ui/species_page.py：第 440–450 行  
* app/db.py：第 995 行起，set_species_batch()  
* app/db.py：第 1423 行起，species_overview()  
  
源码证据：  
  
鸟种页面的 _data_sig() 使用以下记录信息判断页面数据是否变化：  
  
* records 总数；  
* records 最大 ID；  
* confidence 汇总值；  
* species_code 的不同值数量；  
* 照片、鸟点数量；  
* 照片评分和选片状态的汇总值。  
  
但它没有包含 confirmed_code，也没有包含 v_records.eff_code 的变化。  
  
问题在于：  
  
set_species_batch() 的批量改判操作只更新：  
  
* confirmed_code  
* reviewed  
  
不会修改原始 species_code，也不会新增或删除记录。  
  
因此，一次正常的人工批量改判可能出现以下情况：  
  
1. 鸟种 A 的某张照片被人工改判为鸟种 B。  
2. 数据库中的 confirmed_code 已经改变。  
3. records 数量、最大 ID、confidence 汇总和原始 species_code 的不同值数量都没有改变。  
4. _data_sig() 计算出来的签名仍然与之前完全相同。  
5. 用户返回鸟种库列表时，_show_list() 认为数据没有变化，直接跳过重建。  
  
用户可能看到的结果：  
  
* 鸟种 A 的照片数量仍然是旧数字；  
* 鸟种 B 的照片数量没有增加；  
* 某个鸟种实际上已经没有照片，但卡片仍然存在；  
* 新增生效鸟种的卡片没有及时出现；  
* 重新进入应用或强制刷新后，数据才恢复正确。  
  
这是典型的数据库数据已经正确更新，但 UI 缓存签名没有识别出变化的问题。  
  
建议修复方向：  
  
将数据签名改为能够反映生效鸟种变化的签名。  
  
建议考虑：  
  
* COUNT(DISTINCT eff_code)；  
* 生效鸟种代码的稳定汇总；  
* confirmed_code 的变化摘要。  
  
不要只依靠原始 species_code 的不同值数量，因为人工改判的核心变化恰恰发生在 confirmed_code。  
  
同时检查鸟种列表和详情页的刷新机制，确保从待复核页面、查看器以及批量改判入口返回时都能及时更新。  
  
⸻  
  
BT-SP-002：生涯编号在多个鸟种首见时间相同时缺少稳定排序规则  
  
严重程度：P2  
  
涉及文件：  
  
* app/db.py：第 1491–1514 行附近，lifers()  
* app/db.py：第 1423 行附近，species_overview()  
  
源码证据：  
  
lifers() 的核心排序逻辑是：  
  
GROUP BY s.code ORDER BY first_at ASC  
  
其中 first_at 是：  
  
MIN(v.taken_at)  
  
但没有第二排序条件。  
  
同时，代表首见照片的子查询使用：  
  
ORDER BY v2.taken_at ASC LIMIT 1  
  
同样没有第二排序条件。  
  
问题在于：多个鸟种完全可能拥有相同的首见时间。  
  
例如：  
  
* 一张照片同时记录了两种鸟；  
* 两种鸟的首次记录都来自同一次拍摄；  
* 多张照片具有相同的 EXIF 拍摄时间。  
  
这些情况下，多个鸟种的 first_at 完全相同。  
  
SQLite 对排序键相同的记录不保证固定顺序，因此：  
  
* 两个鸟种的生涯编号可能出现不稳定顺序；  
* 同一鸟种有多张相同拍摄时间的照片时，首见代表照片也可能不稳定；  
* 数据库查询计划或数据变化后，用户看到的编号顺序可能发生变化。  
  
这与 BirdTrace 已明确采用的生涯编号规则存在冲突：编号应该由现存数据推导，但也应当具有确定性。  
  
建议修复方向：  
  
为生涯排序增加明确的次级排序规则，例如：  
  
1. first_at ASC  
2. code ASC  
  
首见照片也增加稳定次级排序，例如：  
  
1. taken_at ASC  
2. photo_id ASC  
  
鸟种列表的 species_overview() 也建议采用同一套确定性排序规则，避免同一首见时间的鸟种卡片顺序不稳定。  
  
注意：不建议为了消除排序问题而引入额外的持久化编号字段。当前“从现存记录动态推导生涯编号”的架构可以保留。  
  
⸻  
  
二、待确认的交互设计问题  
  
BT-SP-DESIGN-001：连拍折叠状态下，批量改鸟种究竟应该作用于封面照片还是整组照片？  
  
涉及文件：  
  
* app/ui/species_page.py：第 1040 行起，_render_overview()  
* app/ui/species_page.py：第 909 行起，_batch_change_species()  
* app/core/burst.py：collapse_bursts()  
  
源码行为：  
  
鸟种照片墙在开启连拍折叠时，会先执行：  
  
collapse_bursts(photos, id_key="photo_id")  
  
折叠后的照片行包含：  
  
* group_n  
* group_ids  
  
但页面的 _sel_pool 使用的是折叠后照片的 photo_id。  
  
用户选中一个显示 ×N 的连拍封面后，_batch_change_species() 取得的是被选中的封面照片 ID。  
  
随后 set_species_batch() 也只会处理传入的照片 ID。  
  
所以，批量改鸟种不会自动作用于整个连拍组。  
  
这里暂时不认定为确定缺陷。  
  
因为这可能是有意设计：连拍组只是视觉折叠，批量操作仍然以实际照片为单位。  
  
但从普通用户角度，封面上的 ×N 容易让人认为自己选中的是整组照片。  
  
建议产品层面明确一种语义：  
  
* 选中封面只处理这一张照片；  
* 或选中封面代表整组照片，批量操作覆盖所有组内成员。  
  
无论选择哪种，都应在界面上明确提示，避免用户误以为已经修改了整组。  
  
⸻  
  
三、本轮确认通过的部分  
  
1. 鸟种照片墙使用生效鸟种查询  
  
photos_of_species() 使用：  
  
WHERE v.eff_code=?  
  
因此人工改判后的照片会进入目标鸟种照片墙，而不是继续按照 AI 原始识别结果归类。  
  
多鸟照片也可以分别出现在多个鸟种的照片墙中，因为查询是按鸟种记录筛选，而不是把一张照片限制为只能属于一个鸟种。  
  
这符合 BirdTrace 的多鸟种记录设计。  
  
2. 鸟种照片墙的拒绝片处理符合浏览逻辑  
  
photos_of_species() 没有排除 pick='reject' 的照片，而是将拒绝片排到较后位置。  
  
这意味着：  
  
* 拒绝片仍能在鸟种照片墙中查看；  
* 用户可以通过选片筛选器单独查看拒绝片；  
* 照片墙不会因为选片状态而隐藏用户已经收录的鸟种记录。  
  
这与时间线的浏览逻辑基本一致。  
  
3. 星级与选片筛选逻辑基本一致  
  
鸟种照片墙的 _apply_sp_filters() 与时间线使用相同的核心语义：  
  
* ★1+ 至 ★5：显示达到对应星级的照片；  
* 未评星：显示 rating 为 0 或空的照片；  
* 保留、待定、拒绝：按对应状态筛选；  
* 未标：显示没有选片状态的照片。  
  
没有发现两处筛选条件存在明显的语义反转。  
  
4. 批量改判保留 AI 原始识别结果  
  
set_species_batch() 更新 confirmed_code，而不覆盖 species_code 和 top5_json。  
  
并且通过 from_code 限定只修改当前鸟种的生效记录，不会直接改动同一照片中的其他鸟种记录。  
  
这是正确的设计，建议保留。  
  
5. 删除单条鸟种记录后，生效鸟种统计可以自动重新计算  
  
remove_record() 删除指定记录后：  
  
* 重新整理该照片剩余记录的 rank；  
* 如果还有其他鸟种记录，保留这些记录；  
* 如果全部记录被删除，将照片设置为未识别状态；  
* 提交后标记 Sidecar 同步。  
  
由于鸟种统计和生涯统计均基于 v_records，删除后相关鸟种的照片数、首见时间和生涯编号都能从剩余记录重新计算。  
  
没有发现需要维护额外生涯编号状态的情况。  
  
6. 生涯编号采用现存记录动态推导  
  
lifers() 没有单独维护一个永久编号表，而是根据现存的 v_records 计算首见时间和连续编号。  
  
这与用户此前确定的产品规则一致：  
  
* 删除某鸟种的全部照片后，该鸟种退出生涯清单；  
* 后续编号自动前移；  
* 重新导入后重新按照现存照片的最早时间排序；  
* 全部清空后重新开始。  
  
这个架构方向没有问题，本轮只指出相同首见时间缺少确定性排序的问题。  
  
7. 从鸟种照片墙打开查看器后，能够恢复详情位置  
  
_open() 在查看器关闭后调用 refresh()。  
  
详情页刷新前会记录当前标签页滚动位置，并通过 _schedule_restore() 恢复。  
  
因此，查看照片后返回鸟种详情，不需要重新从顶部寻找原来的位置。  
  
这是一个值得保留的交互细节。  
  
⸻  
  
四、本轮审查范围与验证限制  
  
本轮实际读取了：  
  
* app/ui/species_page.py  
* app/db.py  
* app/core/burst.py  
* app/ui/timeline/__init__.py  
* app/ui/viewer.py  
  
检查了鸟种详情、照片墙、筛选、批量改判、生涯首见、照片删除、查看器返回及相关数据签名。  
  
本轮属于源码静态审查，没有执行 Windows 实机测试，也没有运行专项验证脚本。  
  
因此，本报告记录的是源码能够支持的逻辑问题，不把尚未实测的运行表现说成已经复现。  
  
⸻  
  
五、本轮问题汇总  
  
编号	严重程度	问题  
BT-SP-001	P2	鸟种页面数据签名遗漏人工确认后的生效鸟种变化  
BT-SP-002	P2	生涯编号及首见代表照片缺少相同时间下的稳定排序  
BT-SP-DESIGN-001	待确认	连拍折叠状态下批量改鸟种的作用范围不明确  
  
本轮没有发现需要推翻现有 SQLite + Sidecar 架构、records 多鸟种模型或生涯编号动态推导机制的问题。  
  
⸻  
  
六、下一轮建议  
  
第 17 轮：生涯档案、年鸟统计、年度摄影年鉴与成就系统的一致性审查。  
  
重点检查：  
  
1. 生涯新种数量与鸟种库数量是否一致；  
2. 年鸟与生涯新种的分类是否正确；  
3. 年度统计是否统一使用 eff_code；  
4. 删除或改判照片后年度统计是否及时更新；  
5. 年鉴封面、年度十八图与鸟种照片墙的排序规则是否一致；  
6. 生涯足迹、地区统计与鸟点统计是否存在口径差异；  
7. 成就解锁日期是否会因删除历史照片而正确回退；  
8. 大型图库下生涯档案是否存在重复全库查询。  
  
本轮结束。暂不安排修复，继续积累完整审查清单。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 17 轮：生涯档案、年鸟统计、年度摄影年鉴与成就系统一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库源码静态审查  
审查视角： 普通用户体验 + Python / SQLite / PySide6 代码审查  
本轮结论： 发现 1 个新问题，其他主要统计链路暂未发现明确的新缺陷。  
  
⸻  
  
一、本轮发现的问题  
  
BT-LIFE-001：生涯之最中的「拍摄最多物种」统计的是识别记录条数，而不是照片数量  
  
严重程度：P2  
  
涉及文件：  
  
* app/ui/life_page.py：第 700–713 行附近  
* app/db.py：records 表定义  
* app/db.py：append_record()，第 1250 行附近  
* app/db.py：species_overview()，第 1423 行附近  
  
源码证据：  
  
生涯之最卡片使用：  
  
SELECT v.eff_code, s.cn, s.en, COUNT(*) c  
FROM v_records v  
JOIN species s ON s.code=v.eff_code  
GROUP BY v.eff_code  
ORDER BY c DESC  
LIMIT 3  
  
随后将结果显示为：  
  
拍摄最多：鸟种名称 × 数量  
  
这里的 COUNT(*) 统计的是识别记录数量。  
  
但同一个鸟种在同一张照片中可能存在多条记录：  
  
* records 表没有限制同一照片和同一鸟种只能出现一条记录的唯一约束；  
* append_record() 会直接追加记录；  
* 画框识别可以对同一照片继续追加记录。  
  
因此，如果一张照片中同种鸟有多个独立检测框，或者用户重复追加了同一鸟种记录，这张照片就可能被重复计数。  
  
举例：  
  
照片	鸟种	记录条数  
A.jpg	白鹭	3  
B.jpg	白鹭	1  
C.jpg	白鹭	1  
  
实际拍到白鹭的照片是 3 张，但当前生涯之最可能显示为 5。  
  
为什么这是问题：  
  
BirdTrace 的鸟种照片统计采用的是照片去重口径。  
  
例如 species_overview() 使用：  
  
COUNT(DISTINCT v.photo_id)  
  
因此，同一鸟种在鸟种库、生涯之最中的拍摄数量可能出现不同口径。  
  
普通用户会认为「拍摄最多」代表拍到该鸟种的照片数量，而不是检测框或识别记录数量。  
  
建议修复方向：  
  
将生涯之最的物种拍摄数量改为按 photo_id 去重。  
  
建议采用：  
  
COUNT(DISTINCT v.photo_id)  
  
同时补充一个专项验证场景：  
  
* 同一张照片有同种鸟的多条 records；  
* 另外两张照片各有一条同种鸟记录；  
* 生涯之最应统计为 3 张，而不是记录总数。  
  
不要为了修正这个统计问题而限制用户在一张照片中追加多个检测框。  
  
⸻  
  
二、本轮重点核对结果  
  
1. 生涯新种与年度新种的计算口径  
  
检查了：  
  
* lifers()  
* lifer_feed()  
* year_summary()  
* year_bird_codes()  
* year_bird_photo_ids()  
* yearly_report()  
  
确认：  
  
* 生涯新种根据当前有效鸟种 eff_code 动态计算；  
* 年度新种是生涯首次出现年份等于指定年份的鸟种；  
* 年鸟是今年出现、但生涯首见年份早于今年的鸟种；  
* 人工改判会改变生效鸟种，相关统计也会随 eff_code 重新计算；  
* 删除某鸟种的全部有效记录后，该鸟种会退出生涯新种清单。  
  
没有发现新种和年鸟之间明显的分类错误。  
  
2. 年度回顾与 A4 年鉴是否使用同一套数据  
  
检查了：  
  
* app/ui/year_review_page.py  
* app/ui/yearbook_page.py  
* app/core/yearbook.py  
* yearly_report()  
* year_species()  
* year_geo()  
* year_timeline()  
* year_month_stats()  
* busiest_day()  
  
确认：  
  
年度回顾与 A4 年鉴主要使用同一套数据库方法。  
  
build_doc() 直接调用：  
  
* yearly_report()  
* year_species()  
* year_geo()  
* year_timeline()  
* year_month_stats()  
* busiest_day()  
  
因此两种年度展示没有各自重新计算一套完全独立的统计规则。  
  
这是正确的架构方向。  
  
3. 年度新种与首录地区  
  
检查了 year_species()。  
  
本轮确认其已经区分：  
  
* 代表照片所在地区；  
* 年度首录照片所在地区；  
* 年度首录时间；  
* 年度首录照片 ID。  
  
并且同一鸟种的首录照片存在相同时间时，使用最小 photo_id 作为首录照片。  
  
这避免了此前首录日期与代表照地区混在一起的问题。  
  
没有发现新的首录地区错配问题。  
  
4. 年度省级足迹与鸟点统计  
  
检查了 year_geo() 和年度回顾的 _ensure_geo()。  
  
当前明确采用：  
  
* 年度照片数：按照片去重；  
* 年度鸟种数：按有效鸟种代码去重；  
* 省级地区：按照导入批次的 region_id；  
* 鸟点：只显示具有坐标的鸟点；  
* 地图、悬浮提示和省份排行统一使用 year_geo() 的鸟种数。  
  
特别注意到代码已明确解释，年度足迹统计全部有效记录，而生涯省级足迹的 province_species_counts() 采用 rank=1 主鸟口径。  
  
这是两个不同的统计定义，不应仅因为数字不同就直接认定为错误。  
  
本轮没有把这个已经明确区分的口径登记为缺陷。  
  
5. 成就系统与历史数据变化  
  
检查了：  
  
* stats_summary()  
* achievements_summary()  
* species_unlock()  
* photos_unlock()  
* spots_unlock()  
* streak_days()  
  
确认：  
  
* 鸟种里程碑从当前生涯清单计算；  
* 照片里程碑从当前照片数量计算；  
* 鸟点里程碑从当前有坐标的鸟点计算；  
* 连续观鸟天数从有效识别记录的日期计算；  
* 猛禽和水鸟数量从当前有效鸟种计算。  
  
这些数据不是依赖一个永久不变的成就解锁状态，而是根据当前库内容动态推导。  
  
因此，删除历史照片或鸟种后，成就进度可以重新计算。  
  
这是合理的设计。  
  
6. 生涯时间线和鸟点下钻  
  
检查了：  
  
* lifer_feed()  
* spot_lifer_feed()  
* spot_visits()  
* species_sightings()  
  
确认：  
  
* 生涯首见流使用生涯首次记录；  
* 鸟点筛选使用该鸟点自己的首见时间，而不是要求生涯首见照片必须位于该鸟点；  
* 鸟点下钻统计采用全部有效鸟种记录；  
* 鸟种拍摄日期按日期聚合；  
* 首见地点优先使用鸟点，缺少鸟点时可以显示批次地区。  
  
没有发现此前鸟点筛选导致结果经常为空的旧问题重新出现。  
  
7. 年鉴照片选择与代表照片  
  
检查了：  
  
* year_species()  
* yearly_report()  
* year_timeline()  
* year_month_stats()  
* best_of_year()  
* app/core/yearbook.py  
  
确认年鉴的鸟种代表照、月度精选和年度精选都采用数据库提供的结果，而不是 UI 自行随机选图。  
  
也检查了拒绝片过滤和连拍多样性处理。  
  
本轮没有发现年鉴直接重复填充照片格子的明确新问题。  
  
⸻  
  
三、本轮验证脚本覆盖情况  
  
仓库中存在以下专项脚本：  
  
* tools/verify_life.py  
* tools/verify_year_review.py  
* tools/verify_year_review_tabs.py  
* tools/verify_yearbook.py  
* tools/verify_yearbook_v2.py  
  
已读取部分脚本内容，确认覆盖了：  
  
* 生涯档案数据；  
* 徽章数量及统计数据；  
* 年度回顾统计卡；  
* 年度新种列表；  
* 年度省级鸟种数；  
* 年鉴页数和页序；  
* 150 种合成数据；  
* 多省份地图布局；  
* 首录地区与代表照地区分离；  
* 不同 DPR 下的渲染。  
  
但这些脚本没有明显覆盖本轮发现的「同一照片同一鸟种多条记录时，生涯之最是否按照片去重」场景。  
  
本轮没有实际执行这些脚本，也没有进行 Windows 实机验证。  
  
⸻  
  
四、本轮问题汇总  
  
编号	严重程度	问题  
BT-LIFE-001	P2	生涯之最按识别记录数统计拍摄最多物种，可能重复计算同一照片  
  
本轮没有发现需要重新设计生涯统计、年度新种、年鸟、年鉴数据源或成就系统的理由。  
  
⸻  
  
五、下一轮建议  
  
第 18 轮：静态图库站、鸟种专题页面、公开分享与照片隐私数据一致性审查。  
  
重点检查：  
  
1. 静态图库站中的鸟种总数、年度鸟种数与本地数据库是否一致；  
2. 多鸟照片在公开网站中的归属是否正确；  
3. 人工改判后静态站是否更新原鸟种和目标鸟种；  
4. 删除或撤下照片后旧资源是否仍可能公开；  
5. 分享卡、静态站、鸟种详情是否使用同一套生效鸟种；  
6. 照片署名、地点、GPS、拍摄时间的隐私处理是否一致；  
7. 年度页面和鸟种页面的链接是否可能指向不存在的资源；  
8. 增量发布后旧 manifest、缩略图和大图是否可能残留。  
  
本轮结束。暂不安排修复，继续积累完整审查清单。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 18 轮：静态图库站、鸟种专题页面、公开分享与照片隐私数据一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库源码静态审查  
审查视角： 普通用户体验 + Python / SQLite / PySide6 代码审查  
本轮结论： 发现 1 个新问题，复核 2 个旧问题，提出 1 项待确认设计问题。  
  
⸻  
  
一、本轮发现的新问题  
  
BT-SHARE-001：分享卡署名优先级与统一版权数据源规则相反  
  
严重程度：P2  
  
涉及文件：  
  
* app/ui/share_dialog.py：第 508–516 行  
* app/db.py：第 935–974 行附近，copyright_defaults_get()、effective_copyright()  
* app/ui/share_dialog.py：第 649–675 行，_card_info()  
  
源码证据：  
  
effective_copyright() 的注释明确规定：  
  
1. 照片级版权覆盖；  
2. 照片级明确清空；  
3. 库级默认；  
4. EXIF Artist 不作为版权数据源，只能在分享卡默认值链尾回落。  
  
但分享卡 _build_info() 当前写的是：  
  
cp = self.lib.effective_copyright(self.photo_id)  
self.photographer = (photo.get("artist")  
                     or cp.get("creator") or "")  
  
实际优先级变成：  
  
1. EXIF Artist；  
2. 有效版权 creator。  
  
这与统一版权规则相反。  
  
普通用户可能遇到的情况：  
  
假设：  
  
* EXIF Artist：旧摄影师名称；  
* 库级版权默认：当前摄影师名称；  
* 照片级版权覆盖：另一位摄影师名称。  
  
按照数据库统一版权规则，分享卡应该使用照片级版权覆盖。  
  
但当前代码会优先读取 EXIF Artist，导致分享卡署名与：  
  
* 照片级版权设置；  
* 库级版权设置；  
* 静态站关于页版权信息；  
* 其他使用 effective_copyright() 的功能；  
  
出现不一致。  
  
如果用户为照片单独设置了版权归属，分享卡仍然可能输出 EXIF 中的旧署名。  
  
建议修复方向：  
  
分享卡默认署名应遵循统一数据源：  
  
effective_copyright.creator → EXIF Artist → 用户手动设置  
  
同时保留用户在分享卡输入框中手动修改的最高优先级。  
  
建议补充验证：  
  
测试条件	预期署名  
只有 EXIF Artist	EXIF Artist  
只有库级 creator	库级 creator  
两者都有	库级 creator  
照片级 creator 覆盖库级	照片级 creator  
照片级明确清空 creator	不应回落到 EXIF Artist  
用户手动修改分享卡署名	使用用户手动填写值  
  
特别注意最后第二种情况：明确清空与没有设置是两个不同状态，不能混为一谈。  
  
⸻  
  
二、复核此前的问题：当前版本仍有对应风险  
  
BT-PRIV-001：静态图库站重新生成后，旧图片资源可能残留  
  
原登记：P1，本轮复核仍存在对应源码行为。  
  
涉及文件：  
  
* app/core/static_site.py：第 990–997 行  
* app/core/static_site.py：第 1030–1090 行附近  
  
本轮再次确认：  
  
img_dir.mkdir(parents=True, exist_ok=True)  
  
随后生成过程只对当前需要的 Hash 文件执行写入。  
  
没有看到在重新构建前清理旧 images/ 文件的步骤。  
  
因此：  
  
1. 用户第一次生成网站，照片 A、B、C 均上站；  
2. 用户撤下照片 B；  
3. 第二次生成网站；  
4. 新版 gallery.json 不再引用 B；  
5. 但原有 images/B.*.webp 仍可能留在目录中。  
  
即使网页不再显示 B，旧图片文件仍可能被直接访问。  
  
如果网站已经发布到公开空间，旧资源也可能继续存在于公开部署中。  
  
处理建议：  
  
保留第 10 轮原问题，不重复编号。  
  
修复时应考虑：  
  
* 新建临时站点目录；  
* 完整生成当前站点需要的页面和资源；  
* 检查所有引用资源确实存在；  
* 构建成功后再替换旧站点；  
* 不要在新站构建失败时破坏用户原有的可用网站。  
  
这是公开分享隐私问题，应继续列为高优先级。  
  
BT-PRIV-002：分享卡地点默认值仍可能包含精确鸟点名称  
  
原登记：P2，本轮复核仍存在对应源码行为。  
  
涉及文件：  
  
* app/ui/share_dialog.py：第 472–487 行  
* app/ui/batch_share_dialog.py：第 20–36 行  
  
单张分享卡 _default_place() 仍然可能拼接：  
  
城市·鸟点名  
  
如果没有城市，则可能拼接：  
  
国家·省份·鸟点名  
  
批量分享卡的 _place_with_spot() 也采用类似逻辑。  
  
代码注释明确说明鸟点是精确位置，并提醒发布稀有鸟照片前手动删除。  
  
这意味着用户如果直接采用默认分享卡内容，可能把敏感鸟点名称公开出去。  
  
建议修复方向：  
  
保留原问题，修复时考虑：  
  
* 默认仅使用省、市等较大范围；  
* 精确鸟点名称由用户主动选择是否公开；  
* 单张与批量分享卡采用同一套隐私默认规则；  
* 稀有鸟种可以考虑更严格的默认地点策略。  
  
这项不应只依赖用户每次手动删除。  
  
⸻  
  
三、本轮确认通过的部分  
  
1. 静态网站采用生效鸟种，而不是直接使用 AI 原始鸟种  
  
检查了 app/db.py 的 site_data()。  
  
上站鸟种使用：  
  
v.eff_code  
  
并且鸟种聚合建立在当前有效记录上。  
  
因此人工改判后的鸟种代码能够进入静态站数据构建流程。  
  
没有发现静态站直接忽略 confirmed_code、继续无条件使用 AI 原始 species_code 的问题。  
  
2. 静态网站的低置信过滤规则明确  
  
上站记录必须满足：  
  
* 已人工确认，或原始置信度达到 0.5；  
* 不是视频；  
* 不是拒绝片；  
* 不属于待定片；  
* 不是 1 星或 2 星低星照片；  
* 具有可用文件指纹。  
  
如果一个鸟种的照片全部不满足置信门槛，该鸟种不会出现在网站鸟种清单中。  
  
这与站点只展示精选内容的产品定位一致。  
  
3. 多鸟种记录的静态站数据按生效鸟种代码聚合  
  
site_data() 中使用：  
  
* code_photos  
* sp_info  
* species  
* code_best  
  
按鸟种代码建立专题数据。  
  
鸟种详情页的照片墙从各鸟种对应的 Hash 清单生成。  
  
没有发现直接把所有照片强制合并成一个鸟种专题的代码。  
  
但需要注意：当前数据入口仍然有 rank=1 条件，这个问题放在后面的设计确认项中。  
  
4. 公开站点的精确地点和本地文件路径有明确隔离  
  
site_data() 的注释明确规定：  
  
* 不输出鸟点名称；  
* 不输出鸟点坐标；  
* 不输出本地路径；  
* 不输出 EXIF Artist；  
* 不输出 pick_note；  
* 不输出原图。  
  
站点使用批次地区 region_id，地区分布使用省域中心，而不是直接把用户的鸟点坐标写入网站。  
  
本轮检查的站点数据构建逻辑符合这一原则。  
  
5. 静态站生成器会剔除无法生成缩略图的照片  
  
build_site() 会：  
  
* 检查原图路径是否存在；  
* 调用 ensure_thumbnail()；  
* 256 档缩略图无法生成时，不将该照片保留为有效引用；  
* 使用 _prune_missing() 从站点数据中清除未成功生成资源的照片；  
* 根据实际生成的 1280 档资源重新计算 photos_by_h.big。  
  
这可以避免网页引用一个实际没有生成的缩略图文件。  
  
6. 静态站的图片档位有明确分工  
  
当前构建逻辑采用：  
  
* 256：全站照片墙缩略图；  
* 640：代表照、月墙、年度十八图、作品集封面；  
* 1280：鸟种代表照及 Hero；  
* 1920：上站照片的灯箱展示档。  
  
而且原始照片不直接进入静态站。  
  
这一点符合本地优先、减少原图暴露的原则。  
  
7. Cloudflare 同步的增量逻辑具备完整流程  
  
app/core/site_sync.py 检查了：  
  
* 文件夹扫描；  
* 文件 Hash 计算；  
* check-missing；  
* 分桶上传；  
* upsert-hashes；  
* 创建部署；  
* JWT 过期重试；  
* 取消检查；  
* 文件数和文件大小限制。  
  
当前同步是根据文件夹实际内容构建 manifest，而不是简单把所有本地缓存文件直接上传。  
  
不过，Cloudflare 旧部署资源的实际访问和缓存失效情况仍需真实线上测试，不能仅凭上传流程证明旧资源已完全撤下。  
  
8. 静态站隐私验证脚本覆盖了重要字段  
  
tools/verify_static_site.py 已包含：  
  
* 鸟点名称不出现在站点；  
* GPS、经纬度、路径、Artist、pick_note 等隐私字段检查；  
* 本地路径片段检查；  
* 站点图片资源引用检查；  
* 拒绝片、视频、低置信照片排除；  
* 站点数据结构检查；  
* SEO 图片引用检查。  
  
这些是值得保留的自动化检查。  
  
但脚本没有替代真实部署后的公开资源撤下验证。  
  
⸻  
  
四、待确认的产品设计问题  
  
BT-SITE-DESIGN-001：静态网站是否应该展示多鸟种照片的全部有效鸟种归属？  
  
涉及文件：  
  
* app/db.py：site_data()，第 2614 行起  
* app/db.py：站点照片查询中 v.rank=1 的限制  
* app/core/static_site.py：鸟种专题数据渲染  
  
源码当前使用：  
  
JOIN v_records v ON v.photo_id=p.id AND v.rank=1  
  
这意味着一张照片如果记录了三种鸟，静态网站的数据构建入口只采用 rank=1 的主鸟种。  
  
举例：  
  
一张照片记录：  
  
* 白鹭：rank=1  
* 夜鹭：rank=2  
* 池鹭：rank=3  
  
本地 BirdTrace 支持这三个鸟种分别出现在各自的鸟种照片墙中。  
  
但静态站目前只会将照片归入白鹭专题。  
  
这不直接认定为缺陷。  
  
有两种可能的产品定义：  
  
* 公开站只展示主鸟种，避免一张照片在多个专题重复出现；  
* 公开站展示所有有效鸟种，让多鸟种照片也能在多个专题中被发现。  
  
需要确认用户希望哪一种。  
  
如果选择第二种，仍应考虑公开站的主鸟种代表照、照片数量、月墙、鸟种筛选和 SEO 统计是否统一去重。  
  
不要简单把 SQL 中的 rank=1 删除，因为这可能改变网站照片总数、鸟种数量和代表照片选择规则。  
  
⸻  
  
五、本轮问题汇总  
  
编号	严重程度	问题  
BT-SHARE-001	P2	分享卡署名优先级与统一版权数据源规则相反  
BT-PRIV-001	P1，旧问题复核	静态站重新生成可能残留已撤下的旧图片  
BT-PRIV-002	P2，旧问题复核	分享卡默认地点可能公开精确鸟点名称  
BT-SITE-DESIGN-001	待确认	静态站是否展示多鸟种照片的全部有效鸟种归属  
  
⸻  
  
六、本轮审查限制  
  
本轮实际读取：  
  
* app/core/static_site.py  
* app/core/site_sync.py  
* app/ui/share_dialog.py  
* app/ui/batch_share_dialog.py  
* app/db.py  
* tools/verify_static_site.py  
* tools/verify_site_sync.py  
* tools/verify_share_dialog.py  
  
本轮属于源码静态审查，没有实际运行验证脚本，没有进行 Cloudflare 线上部署测试，也没有用浏览器验证旧资源撤下后的可访问性。  
  
因此，公开资源残留属于源码可证明的风险，线上是否仍可访问还需要部署环境验证。  
  
⸻  
  
七、下一轮建议  
  
第 19 轮：版权元数据、EXIF/XMP 写回、Sidecar 同步与多机恢复的一致性审查。  
  
重点检查：  
  
1. 照片级版权覆盖、明确清空和库级默认是否保持三态；  
2. 分享卡、静态站、XMP 写回是否统一调用有效版权接口；  
3. XMP 写回失败是否会影响人工确认和数据库数据；  
4. EXIF Artist 与版权 creator 是否正确区分；  
5. Sidecar 是否保存照片级版权覆盖；  
6. 多机同步时版权覆盖是否发生冲突或丢失；  
7. 删除、重命名、移动照片后版权元数据是否仍能恢复；  
8. 批量分享卡是否与单张分享卡使用相同的署名优先级。  
  
本轮结束。暂不安排修复，继续积累完整审查清单。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 19 轮：版权元数据、EXIF/XMP 写回、Sidecar 同步与多机恢复一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库源码静态审查  
审查视角： 普通用户体验 + Python / SQLite / EXIF / XMP 代码审查  
本轮结论： 发现 1 个明确问题，提出 1 项同步行为待确认。  
  
⸻  
  
一、本轮发现的明确问题  
  
BT-XMP-001：鸟种 XMP 写回会整体替换已有 XMP 数据包，可能丢失 Lightroom 等软件写入的其他元数据  
  
严重程度：P1  
  
涉及文件：  
  
* app/core/xmp_write.py：第 39–67 行，build_xmp()  
* app/core/xmp_write.py：第 240–292 行，_rebuild_jpeg()  
* app/core/xmp_write.py：第 335–348 行，write_xmp()  
* app/core/xmp_write.py：第 744–770 行，maybe_write_for_photo()  
  
源码证据：  
  
maybe_write_for_photo() 每次执行时，会重新构造一份 XMP：  
  
return write_xmp(  
    path,  
    build_xmp(  
        kws,  
        (r["ts"] or "")[:19].replace(" ", "T")[:10],  
        rights,  
        rating=r["rating"] or 0  
    )  
)  
  
build_xmp() 只生成 BirdTrace 当前需要的字段：  
  
* dc:subject：鸟种关键词；  
* photoshop:DateCreated：拍摄日期；  
* dc:rights：版权声明；  
* xmp:Rating：星级；  
* MicrosoftPhoto:Rating：Windows 兼容星级。  
  
随后 _rebuild_jpeg() 遇到已有 XMP 段时：  
  
if is_xmp and not xmp_done:  
    out += new_xmp_seg  
    xmp_done = True  
    continue  
  
也就是直接用新生成的 XMP 段替换原来的 XMP 段。  
  
原有 XMP 数据不会先解析并合并到新数据包。  
  
普通用户可能遇到的情况：  
  
假设用户已经用 Lightroom 或其他软件给照片写入：  
  
* 标题；  
* 描述；  
* 关键词；  
* 版权信息；  
* 地理位置；  
* Lightroom 专有元数据；  
* 其他软件的自定义 XMP 字段。  
  
随后在 BirdTrace 中开启 XMP 写回，并人工确认鸟种。  
  
BirdTrace 重新生成 XMP 后，上述未被 BirdTrace 重建的字段可能消失。  
  
这里需要特别区分：  
  
* JPEG 图像像素没有改变；  
* EXIF 段在该写回路径中会被保留；  
* 但原有 XMP APP1 数据包中的其他元数据可能被替换掉。  
  
因此，当前代码实现的“原图像素不动”，不等于“原图元数据不受影响”。  
  
现有验证脚本的不足：  
  
tools/verify_xmp.py 确实验证了：  
  
* 首次写入；  
* 二次替换；  
* JPEG 像素不变；  
* 文件结构可正常解码；  
* 临时文件清理；  
* Windows 瞬时占用重试；  
* 最终失败时原件逐字节不变。  
  
但它还没有验证：  
  
原有 XMP 中与 BirdTrace 无关的第三方字段，在 BirdTrace 写回后是否完整保留。  
  
现有测试反而明确验证了旧 XMP 被整段替换：  
  
check(  
    "替换种" in back2 and "斑头大翠鸟" not in back2,  
    "旧段被整段替换"  
)  
  
建议修复方向：  
  
1. 优先采用 XML 层面的合并更新，而不是重新生成后整体替换。  
2. 只更新 BirdTrace 需要管理的字段。  
3. 不认识的命名空间、字段和其他软件元数据必须保留。  
4. 对已有 XMP 的 JPEG 增加专项验证，模拟 Lightroom 或其他软件写入的额外字段。  
5. 如果暂时无法安全合并，至少应在启用写回前明确告知用户：现有 XMP 元数据可能被替换。  
  
建议增加以下自动化测试：  
  
测试场景	预期结果  
原文件没有 XMP	正常新增 BirdTrace XMP  
原文件已有 BirdTrace XMP	正常更新 BirdTrace 字段  
原文件有第三方 XMP 字段	第三方字段完整保留  
原文件同时有鸟种关键词、标题、描述	更新鸟种后其他字段不丢失  
原文件已有版权信息	按明确的字段所有权规则更新  
写入中途失败	原文件逐字节不变  
  
这项问题应优先于一般界面优化处理，因为它涉及用户原有照片元数据的安全。  
  
⸻  
  
二、待确认的同步行为  
  
BT-XMP-DESIGN-001：修改版权信息后，是否应该自动更新已经写入照片的 XMP？  
  
涉及文件：  
  
* app/db.py：第 927–974 行，版权设置与统一有效版权接口  
* app/db.py：第 980–994 行，_xmp_touch()  
* app/ui/copyright_dialog.py：第 119–128 行，_save()  
* app/ui/settings_page.py：第 146–190 行，库级默认版权设置  
* app/core/xmp_write.py：第 744–770 行，maybe_write_for_photo()  
  
目前观察到：  
  
人工确认鸟种时：  
  
set_confirmed() 会调用 _xmp_touch()。  
  
批量改判鸟种时：  
  
set_species_batch() 会在 XMP 写回开启时调用 maybe_write_for_photo()。  
  
修改单张照片版权时：  
  
set_photo_copyright() 只更新 cp_json 并标记 Sidecar 脏目录，没有触发 XMP 写回。  
  
修改库级默认版权时：  
  
copyright_defaults_set() 只更新数据库设置，没有触发照片文件写回。  
  
因此，可能出现这样的情况：  
  
1. 用户已经开启 XMP 写回；  
2. 照片此前已成功写入旧版权声明；  
3. 用户后来在 BirdTrace 修改了照片级版权；  
4. SQLite 和 Sidecar 已经更新；  
5. 照片原文件中的 XMP 仍然保留旧版权声明。  
  
库级默认版权发生变化时也存在类似情况。  
  
这里暂不登记为确定缺陷。  
  
目前界面文字主要承诺“人工确认鸟种时写入 XMP”，并没有明确承诺数据库版权编辑后立即自动更新所有照片文件。  
  
需要产品确定：  
  
* XMP 是确认鸟种时的一次性写入；  
* 还是开启后，BirdTrace 管理的鸟种、日期、版权字段发生变化时都保持同步。  
  
如果选择后者，应考虑批量更新、失败重试、离线照片、文件只读和用户外部修改冲突，不能简单地在每次设置变化时同步扫描全库。  
  
⸻  
  
三、本轮确认通过的部分  
  
1. 照片级版权三态模型已经实现  
  
涉及：  
  
* app/db.py：第 920–974 行；  
* app/ui/copyright_dialog.py：第 1–128 行。  
  
当前五个字段：  
  
* creator；  
* copyright_owner；  
* copyright_notice；  
* credit_line；  
* rights_usage_terms。  
  
每个字段支持：  
  
状态	数据含义  
留空	继承库级默认  
填写内容	本照片覆盖  
明确置空	不使用库级默认  
  
effective_copyright() 对照片级字段进行逐字段覆盖。  
  
没有发现照片级覆盖必须整份替换库级默认、导致其他字段丢失的问题。  
  
这是合理的三态设计，应保留。  
  
2. 版权编辑界面能够区分继承和明确清空  
  
CopyrightDialog 中：  
  
* 普通空输入框表示继承；  
* 填写内容表示覆盖；  
* ∅ 置空 表示明确不使用默认值。  
  
保存时：  
  
if self.clears[key].isChecked():  
    overrides[key] = None  
else:  
    val = self.edits[key].text().strip()  
    if val:  
        overrides[key] = val  
  
这个逻辑与数据库三态定义一致。  
  
3. 照片级版权覆盖已经纳入 Sidecar  
  
涉及：  
  
* app/core/sidecar.py：第 65–142 行；  
* app/core/sidecar.py：第 158–270 行。  
  
写出时：  
  
if cp:  
    entry["cp"] = cp  
  
导入时：  
  
if entry.get("cp") and not p["cp_json"]:  
    lib.conn.execute(  
        "UPDATE photos SET cp_json=? WHERE id=?",  
        (entry["cp"], photo_id)  
    )  
  
照片级版权覆盖以原始 JSON 字符串形式进入 Sidecar，回填时仍保存原始 JSON。  
  
因此，像：  
  
{"creator": null}  
  
这样的明确清空状态可以随照片目录迁移。  
  
没有发现 Sidecar 回填会主动覆盖目标库已有照片级版权设置的行为。  
  
4. Sidecar 的本地优先原则保持一致  
  
当前代码对照片级版权的回填采用：  
  
* 目标库已有 cp_json：不覆盖；  
* 目标库没有 cp_json：从 Sidecar 回填。  
  
这与项目已经确定的多机同步原则一致：本地已有编辑优先。  
  
没有建议改变 SQLite 是唯一工作存储、Sidecar 是镜像同步机制的架构。  
  
5. Sidecar 文件写入具备原子替换和失败保留机制  
  
涉及：  
  
* app/core/sidecar.py：第 36–60 行；  
* app/db.py：第 2037–2087 行。  
  
当前写入方式：  
  
* 唯一临时文件名；  
* os.replace() 原子替换；  
* Windows 隐藏属性；  
* 写入失败返回失败；  
* flush 失败保留脏目录；  
* 恢复可写后再次 flush。  
  
这部分设计符合轻量本地优先的要求。  
  
6. XMP 写回有明确的 opt-in 开关  
  
涉及：  
  
* app/ui/settings_page.py：第 180–190 行；  
* app/ui/settings_page.py：第 759–775 行。  
  
XMP 鸟种写回默认关闭。  
  
首次启用时会明确提示用户：  
  
* 会修改照片文件；  
* 建议先使用副本测试；  
* JPEG 才支持；  
* 原子写入失败时不改变原文件。  
  
这比默认静默修改照片安全得多。  
  
7. XMP 写回失败不会阻止人工确认入库  
  
_xmp_touch() 将写回操作包在异常捕获中。  
  
人工确认先完成数据库提交，再尝试 XMP 写回。  
  
因此，即使照片文件只读、离线或写回失败，也不会因此撤销用户已经完成的鸟种确认。  
  
这是正确的职责隔离。  
  
8. XMP 写入具备原子性和 Windows 文件占用重试  
  
涉及：  
  
* app/core/xmp_write.py：第 300–348 行。  
  
当前实现：  
  
* 同目录唯一临时文件；  
* 原子替换；  
* Windows 瞬时性 PermissionError 有上限重试；  
* 非瞬时错误快速失败；  
* 失败清理临时文件；  
* 原文件保持不变。  
  
tools/verify_xmp.py 还设计了故障注入测试，覆盖多次替换失败、临时文件创建失败、磁盘写入失败等情形。  
  
9. 星级写回与鸟种写回分开管理  
  
app/core/xmp_write.py 中，write_rating() 对 XMP 和 EXIF 星级字段采用专门的局部更新逻辑。  
  
它与 write_xmp() 整体构建 BirdTrace XMP 的实现不同。  
  
这两条路径应继续分开审查，不能把鸟种 XMP 写回的实现直接套用到星级写回。  
  
⸻  
  
四、本轮验证覆盖情况  
  
已读取：  
  
* app/core/sidecar.py  
* app/core/xmp_write.py  
* app/db.py  
* app/ui/copyright_dialog.py  
* app/ui/settings_page.py  
* app/exif.py  
* tools/verify_sidecar.py  
* tools/verify_xmp.py  
* tools/verify_share_exif.py  
  
发现的测试缺口：  
  
1. tools/verify_sidecar.py 没有看到照片级版权覆盖及明确清空的专门断言。  
2. tools/verify_xmp.py 没有验证第三方 XMP 字段在写回后是否保留。  
3. 没有看到版权编辑后 XMP 是否自动更新的端到端验证。  
4. 没有看到库级默认版权修改后，已经写入 XMP 的照片如何处理的专项验证。  
  
本轮没有实际运行这些脚本，也没有在 Lightroom、Windows 资源管理器或其他外部软件中验证写回结果。  
  
⸻  
  
五、本轮问题汇总  
  
编号	严重程度	问题  
BT-XMP-001	P1	鸟种 XMP 写回整体替换现有 XMP，可能丢失第三方元数据  
BT-XMP-DESIGN-001	待确认	修改版权后是否应该自动更新已经写入照片的 XMP  
  
⸻  
  
六、下一轮建议  
  
第 20 轮：文件系统变动、照片移动/改名、Sidecar 生命周期与数据库恢复的一致性审查。  
  
重点检查：  
  
1. 照片在外部被改名或移动后，Sidecar 能否正确找到对应 Hash；  
2. 照片被移入隔离区、恢复、重新链接后，Sidecar 是否仍能正确写回；  
3. 照片被从 BirdTrace 移除后，Sidecar 是否会保留已经删除的旧照片条目；  
4. 同一个文件夹被两个图库管理时，Sidecar 合并是否会覆盖彼此的数据；  
5. 照片 Hash 改变后，旧标注如何处理；  
6. 文件夹重命名、移动、离线、重新接入时，脏目录是否能够正确恢复；  
7. Sidecar 写入与数据库提交之间发生异常退出时，是否存在永久不同步的窗口；  
8. 换电脑重新导入时，版权、鸟种、评分、标签、鸟点、选片状态能否完整恢复。  
  
本轮结束。暂不安排修复，继续积累完整审查清单。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 20 轮：文件系统变动、照片移动/改名、Sidecar 生命周期与数据库恢复一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库源码静态审查  
审查视角： 普通用户体验 + Python / SQLite / 文件系统代码审查  
本轮结论： 发现 3 个新问题，另有 1 项多机冲突行为需要产品确认。  
  
⸻  
  
一、本轮发现的问题  
  
BT-FS-003：重链接兼容按文件名匹配后，没有更新数据库中的文件 Hash  
  
严重程度：P1  
  
涉及文件：  
  
* app/db.py：第 2103–2110 行，relink_photos() 说明；  
* app/db.py：第 2136–2160 行，实际匹配和更新；  
* tools/verify_offline.py：第 174–180 行附近，按同名不同内容兼容重链接测试。  
  
源码行为：  
  
重链接顺序是：  
  
1. 同名文件且 Hash 相同；  
2. 改名文件，通过大小预筛和 Hash 找回；  
3. 同名且唯一的文件，即使 Hash 不同，也允许兼容重链接。  
  
第三种情况下，代码最终只执行：  
  
self.conn.execute(  
    "UPDATE photos SET path=?, missing=0 WHERE id=?",  
    (str(target), r["id"]))  
  
没有更新 file_hash，也没有更新 size、mtime。  
  
而 tools/verify_offline.py 明确测试并接受了这种行为：  
  
* 原照片 d.jpg；  
* 删除原文件；  
* 在新目录创建同名但内容不同的 d.jpg；  
* 重链接结果仍然是成功。  
  
实际风险：  
  
假设用户原来有一张照片：  
  
* 文件名：d.jpg  
* 原 Hash：H1  
* 原鸟种记录：白鹭  
* 评分：五星  
  
原图被重新保存，内容发生变化，实际 Hash 已变为 H2。  
  
用户执行重链接后：  
  
* 数据库 path 指向新文件；  
* 数据库 file_hash 仍是 H1；  
* 照片的识别记录和评分继续关联在旧照片 ID 上。  
  
这会产生两个问题：  
  
问题一：后续去重不准确。  
  
existing_hashes() 使用数据库中的 file_hash 判断重复。  
  
此时数据库保存 H1，而真实文件是 H2。重新导入同一份 H2 文件时，可能无法被识别为已有照片。  
  
问题二：Sidecar 身份不一致。  
  
Sidecar 使用 file_hash 作为照片身份键。  
  
新文件实际 Hash 是 H2，但数据库仍然用 H1 写出标注。  
  
以后换电脑，直接按实际文件 Hash H2 导入时，无法匹配到原来 H1 的 Sidecar 条目。  
  
建议修复方向：  
  
需要明确区分两种情况：  
  
* 内容 Hash 相同：安全重链接，只更新路径和文件状态；  
* 内容 Hash 不同：不能继续当成普通的 Hash 重链接。  
  
如果产品确实需要支持“重新保存过的同一照片”按名称兼容找回，应明确提示用户，并在确认后更新文件身份信息，同时考虑旧 Sidecar 标注迁移和旧 Hash 条目的处理。  
  
建议新增验证：  
  
场景	预期  
同名同 Hash	正常重链接，Hash 不变  
改名同 Hash	正常重链接，Hash 不变  
同名不同 Hash	明确进入兼容处理，不静默保留旧 Hash  
兼容重链接后再次导入	不应把同一新文件重复编目  
兼容重链接后导出 Sidecar	新文件身份与 Sidecar Hash 一致  
兼容重链接后换电脑	原有人工标注能够按既定规则恢复  
  
这项涉及照片身份和长期标注恢复，应列为高优先级。  
  
⸻  
  
BT-FS-004：重新链接功能的扩展名白名单没有覆盖全部可导入文件  
  
严重程度：P2  
  
涉及文件：  
  
* app/db.py：第 2113–2123 行；  
* app/exif.py：第 11 行；  
* app/core/exporter.py：第 22–26 行；  
* app/core/video.py：第 11–18 行；  
* app/core/importer.py：第 22–32 行。  
  
当前 relink_photos() 使用自己的扩展名列表：  
  
exts = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif",  
        ".bmp", ".tif", ".tiff")  
  
但实际导入支持范围更大：  
  
普通图片：  
  
SUPPORTED_EXTS 还包括 .mpo。  
  
RAW：  
  
RAW_EXTS 包括：  
  
* .arw  
* .cr2  
* .cr3  
* .nef  
* .raf  
* .orf  
* .rw2  
* .dng  
* .pef  
* .srw  
* .kdc  
* .dcr  
  
视频：  
  
VIDEO_EXTS 包括：  
  
* .mp4  
* .mov  
* .avi  
* .mkv  
  
importer.py 明确把普通图片、RAW 和视频扩展名合并到 _IMPORT_EXTS。  
  
但 relink_photos() 没有使用这个统一集合。  
  
普通用户可能遇到的情况：  
  
用户将照片库所在移动硬盘更换电脑或移动目录。  
  
如果库中包含：  
  
* MPO；  
* RAW 附属文件；  
* 视频；  
  
这些文件即使实际存在于新目录，也不会进入重链接候选扫描。  
  
用户可能误以为文件丢失，只能手动处理。  
  
特别是视频已经作为正式编目对象支持，重链接却不支持视频，这属于功能范围不一致。  
  
建议修复方向：  
  
重链接扫描应复用项目统一的可管理文件扩展名定义，而不是长期维护另一套独立白名单。  
  
同时要注意 RAW 附属文件的处理：它们可能保存在 raw_path、raw_hash，不能只处理主照片的 photos.path。  
  
建议验证：  
  
1. JPG、MPO、RAW、DNG、MP4、MOV、AVI、MKV 分别移动后都能被扫描发现；  
2. RAW 附属文件路径变化后，主照片与 RAW 配对关系仍然正确；  
3. 重链接不会把 RAW 附属文件误当作独立主照片；  
4. 视频重链接后仍能正常播放和生成缩略图。  
  
⸻  
  
BT-FS-005：增量扫描没有覆盖 RAW 和视频，扫描结果与实际导入范围不一致  
  
严重程度：P2  
  
涉及文件：  
  
* app/core/scan.py：第 38–65 行；  
* app/core/importer.py：第 22–32 行；  
* app/core/video.py：第 11–18 行。  
  
scan_increment() 当前只导入：  
  
from ..exif import SUPPORTED_EXTS  
  
后续文件过滤也只检查：  
  
f.suffix.lower() not in SUPPORTED_EXTS  
  
而项目的正式导入入口已经支持：  
  
SUPPORTED_EXTS | RAW_EXTS | VIDEO_EXTS  
  
这会造成两个入口的能力不一致。  
  
普通用户可能遇到的情况：  
  
用户在一个已登记的扫描目录中新增视频或 RAW 文件。  
  
手动导入页面可以识别这些文件，但增量扫描结果不会把它们列入新增候选。  
  
同样，如果用户移动了 RAW 或视频文件，扫描结果也无法按当前的扩展名过滤规则发现它们。  
  
建议修复方向：  
  
明确增量扫描的目标范围：  
  
* 如果它负责扫描整个 BirdTrace 可管理文件集合，就应该与正式导入范围统一；  
* 如果它只负责普通成品图片，应在界面明确说明，不应让用户误以为已经扫描完整个目录。  
  
RAW 附属文件还要沿用现有主照片配对规则，不应重复创建独立编目记录。  
  
建议增加专项验证：  
  
新增文件类型	增量扫描预期  
JPG	发现新增  
MPO	发现新增  
RAW	按既定配对规则处理  
DNG	按既定配对规则处理  
MP4	发现新增  
MOV	发现新增  
AVI	发现新增  
MKV	发现新增  
  
⸻  
  
二、Sidecar 生命周期检查  
  
1. Hash 作为身份键的基本设计保持一致  
  
sidecar.py 使用：  
  
out[r["file_hash"]] = entry  
  
导入回填时使用：  
  
entry = cache[key].get(fh)  
  
这意味着文件改名、目录移动，只要内容 Hash 不变，Sidecar 仍然可以找到对应照片。  
  
这是项目当前 Sidecar 架构的核心优势，应继续保留。  
  
但 BT-FS-003 所述的“内容变化后仍保留旧 Hash”会破坏这个身份规则。  
  
2. Sidecar 合并会保留当前图库不认识的 Hash 条目  
  
export_folder() 的合并逻辑：  
  
merged = {h: e for h, e in existing.items() if h not in mine}  
merged.update(mine)  
  
这意味着：  
  
* 当前图库已有的 Hash：使用当前 SQLite 数据生成的条目；  
* 当前图库没有的 Hash：保留 Sidecar 原有条目。  
  
这与多台电脑共用照片目录时保留其他图库条目的设计一致。  
  
因此，不能简单建议每次 flush 都清空 Sidecar 再重新生成。  
  
3. 从 BirdTrace 移除照片不会主动删除 Sidecar 条目  
  
remove_photo() 会删除：  
  
* records；  
* exif；  
* photo_tags；  
* collection_photos；  
* photos；  
* 对应缩略图缓存。  
  
但没有主动清理 Sidecar 中对应 Hash。  
  
同时，export_folder() 会保留当前图库不认识的条目。  
  
本轮不将其直接登记为缺陷。  
  
因为原图没有删除，用户可能希望将来重新导入时还能通过 Sidecar 恢复标注。直接清理可能反而损害用户数据。  
  
不过，项目应明确区分：  
  
* 从图库移除照片；  
* 永久删除照片；  
* 从 Sidecar 同步体系中彻底移除某个照片身份。  
  
这三种操作不应使用相同的语义。  
  
4. 隔离和恢复会按新路径标记 Sidecar 脏目录  
  
quarantine_move() 在数据库路径更新后标记照片所在目录。  
  
quarantine_restore() 恢复原路径后也会标记照片所在目录。  
  
因此，当前路径下的 Sidecar 可以在定时 flush 或退出 flush 时更新。  
  
但旧目录中的历史 Hash 条目会因“保留未知条目”的合并策略继续存在。  
  
这属于需要结合多机恢复策略明确的生命周期行为，不直接认定为错误。  
  
5. Sidecar 异常退出仍存在内存脏标记丢失窗口  
  
_sc_dirty 是内存集合。  
  
flush_sidecars() 会先把待处理目录从集合中取出，再执行文件写入。  
  
正常写入失败时会重新加入脏集合，这是正确的。  
  
但如果进程在数据库提交后、Sidecar flush 前异常终止，脏目录集合会随进程消失。  
  
这属于第 2 轮已经登记的：  
  
BT-DB-007：Sidecar 待同步状态只存在内存，异常退出可能丢同步任务。  
  
本轮不重复登记。  
  
需要保留该问题，后续统一修复时再决定是否需要持久化待同步状态，或者通过启动时的可靠重建机制补偿。  
  
⸻  
  
三、待确认的多图库冲突设计  
  
BT-SIDECAR-DESIGN-001：两个图库同时管理同一照片文件夹时，谁拥有最终写入权？  
  
当前 export_folder() 的策略是：  
  
* 先读取已有 Sidecar；  
* 保留本库不认识的 Hash；  
* 当前图库认识的 Hash 使用本库数据覆盖。  
  
假设：  
  
1. 电脑 A 和电脑 B 都有各自独立的 SQLite 数据库；  
2. 两个图库引用同一个照片文件夹；  
3. 两边都修改了同一张照片的鸟种或评分；  
4. 两边分别 flush。  
  
当前逻辑没有字段级版本、修改时间比较或冲突记录。  
  
因此，当前写入 Sidecar 的图库可能覆盖另一台电脑先前写入的同一照片数据。  
  
这不代表当前设计一定错误。  
  
项目已经明确采用“本地已有编辑优先”，而 Sidecar 是标注镜像与恢复机制，不是完整的实时多机数据库。  
  
需要明确产品承诺：  
  
* 允许同一照片在两台电脑独立编辑，最后写入者生效；  
* 还是要求发现冲突并提示用户选择；  
* 或者规定同一时间只允许一台图库负责写入同一照片文件夹。  
  
如果选择冲突提示，应继续保持 SQLite 为唯一工作存储，Sidecar 仍然只负责交换和恢复，不应演变为第二套查询数据库。  
  
⸻  
  
四、本轮确认通过的部分  
  
1. relink_photos() 对同名 Hash 一致、改名后 Hash 一致的文件有可靠匹配路径。  
2. 改名文件支持通过文件大小预筛后再计算 Hash。  
3. taken 集合可以避免同一个候选文件被重复分配给多张照片。  
4. 重链接后会调用 invalidate_file_status()，避免继续使用旧的离线/丢失状态缓存。  
5. relink_photos() 成功后会标记新路径所在目录的 Sidecar 脏状态。  
6. quarantine_restore() 在恢复成功后更新照片路径，并还原隔离前的选片状态。  
7. apply_entry() 保留本地人工确认优先级，普通 Sidecar 记录不会覆盖已有人工记录。  
8. Sidecar 对鸟种、评分、鸟点、美学分、选片状态、标签和照片级版权均有回填入口。  
9. apply_for_imports() 按源文件夹缓存 Sidecar，避免同一批导入反复读取同一个文件夹文件。  
10. export_folder() 对未知 Hash 条目的保留机制与多机数据恢复定位一致。  
  
⸻  
  
五、本轮问题汇总  
  
编号	严重程度	问题  
BT-FS-003	P1	按同名兼容重链接后没有更新文件 Hash，照片身份与实际内容不一致  
BT-FS-004	P2	重链接扩展名白名单遗漏 MPO、RAW、视频等受支持文件  
BT-FS-005	P2	增量扫描只处理普通图片扩展名，未覆盖 RAW 和视频  
BT-SIDECAR-DESIGN-001	待确认	多图库同时编辑同一照片时缺少明确冲突处理规则  
  
另有旧问题 BT-DB-007，本轮确认其内存脏标记机制仍然存在，但不重复登记。  
  
⸻  
  
六、本轮测试限制  
  
本轮实际读取：  
  
* app/core/sidecar.py  
* app/core/importer.py  
* app/core/scan.py  
* app/core/offline.py  
* app/db.py  
* app/exif.py  
* app/core/exporter.py  
* app/core/video.py  
* tools/verify_sidecar.py  
* tools/verify_relink.py  
* tools/verify_offline.py  
  
没有实际运行验证脚本。  
  
现有 tools/verify_offline.py 已覆盖：  
  
* 同名 Hash 匹配；  
* 改名后按 Hash 找回；  
* 同名假货不误配；  
* 同名不同内容按兼容规则链接。  
  
但没有验证兼容重链接后数据库 Hash 是否更新，也没有验证重链接后 Sidecar 在另一台电脑上的恢复结果。  
  
本轮结论均为源码静态审查结果，不代表已在 Windows 设备上完成实机验证。  
  
⸻  
  
七、下一轮建议  
  
第 21 轮：RAW/JPG 配对、附属文件路径管理、重命名与批量导出一致性审查。  
  
重点检查：  
  
1. RAW 附属文件是否随主照片移动、改名、重链接；  
2. JPG 与 RAW 的 Hash、路径、文件丢失状态是否独立且一致；  
3. RAW 配对关系是否会在重复导入、重新导入时错配；  
4. 批量导出和原地重命名是否同步更新 RAW 附属文件；  
5. 主照片删除、移除、隔离和恢复时，RAW 附属文件是否保留正确关系；  
6. RAW 文件变化后是否会影响主照片识别、缩略图和 Sidecar；  
7. 视频和普通图片的文件生命周期是否有不必要的混用；  
8. 重新链接、扫描和导入是否使用一致的文件类型定义。  
  
本轮结束。暂不安排修复，继续积累完整审查清单。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 21 轮：RAW/JPG 配对、附属文件路径管理、重命名与批量导出一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库源码静态审查  
审查视角： 普通用户体验 + Python / SQLite / 文件系统代码审查  
本轮结论： 发现 1 个新问题，确认 1 个既有问题仍需关注，另有 1 项测试覆盖缺口。  
  
⸻  
  
一、本轮发现的新问题  
  
BT-RAW-001：原地重命名 RAW/JPG 配对文件后，没有同步更新数据库中的 raw_path  
  
严重程度：P2  
  
涉及文件：  
  
* app/db.py：第 296–307 行，raw_path、raw_hash 字段；  
* app/core/exporter.py：第 84–97 行，sibling_pair()；  
* app/core/exporter.py：第 125–177 行，plan_ops()；  
* app/core/exporter.py：第 286–315 行，apply_rename_to_db()。  
  
源码证据：  
  
数据库已经为主照片保存了：  
  
* raw_path：RAW 附属文件路径；  
* raw_hash：RAW 附属文件 Hash。  
  
导出计划通过 sibling_pair() 找同目录、同 stem 的文件，并将 JPG 和 RAW 规划成相同的新文件名。  
  
但执行完成后，apply_rename_to_db() 只更新：  
  
UPDATE photos SET path=?, missing=0, size=...  
  
没有同步更新：  
  
raw_path  
  
也没有根据 RAW 文件的实际移动结果重新校验附属关系。  
  
用户可能遇到的情况：  
  
原始文件：  
  
照片库/  
  DSC0001.jpg  
  DSC0001.ARW  
  
数据库：  
  
photos.path = DSC0001.jpg  
photos.raw_path = DSC0001.ARW  
  
用户执行原地重命名：  
  
2026-05-01_白鹭_0001.jpg  
2026-05-01_白鹭_0001.ARW  
  
实际文件已经改名成功，但数据库可能仍然保存旧的 raw_path。  
  
之后其他功能如果根据 raw_path 查找 RAW，就会找不到原文件。  
  
这不是简单的界面显示问题，而是数据库中的附属文件关系与磁盘实际状态不一致。  
  
建议修复方向：  
  
1. 原地重命名时，主照片和 RAW 附属文件应作为一个可追踪的操作组。  
2. 只有 RAW 文件实际重命名成功，才更新对应 raw_path。  
3. 如果 JPG 成功、RAW 失败，应明确保留实际状态，不能假定两者都成功。  
4. 更新数据库后重新核对 raw_path 和磁盘文件。  
5. 如果 RAW 附属文件不在主照片同目录，应该使用数据库保存的 raw_path，而不是只靠同名文件猜测。  
  
建议新增验证：  
  
场景	预期  
JPG+RAW 同目录同名	两者同时改名，raw_path 更新  
JPG 改名成功，RAW 改名失败	数据库仍指向真实 RAW 文件  
RAW 离线	不应生成错误的新 raw_path  
RAW 与 JPG 原本不同目录	不应错误猜测附属文件  
重命名后重启软件	RAW 仍能正确找到  
重命名后再次导出	不应遗漏 RAW  
  
⸻  
  
二、RAW 配对与导出逻辑检查  
  
1. RAW 附属关系已经在数据库中独立保存  
  
photos.raw_path 和 photos.raw_hash 的设计是合理的。  
  
JPG 主照片承担：  
  
* 鸟种识别；  
* 美学评分；  
* 时间线展示；  
* 作品集与标签关联。  
  
RAW 作为附属文件保存，不重复参与普通照片管理。  
  
这与 BirdTrace 当前产品定位一致，不建议把 RAW 改造成独立的全功能管理对象。  
  
2. 导出器能够按同名文件寻找 RAW/JPG 配对  
  
sibling_pair() 会：  
  
* JPG/JPEG 查找同 stem RAW；  
* RAW 查找同 stem JPG；  
* 检查文件是否真实存在；  
* 避免把文件自身当成配对对象。  
  
plan_ops() 会让主文件和配对文件共用新的 stem，同时保留各自扩展名。  
  
3. 批量复制时不会直接修改原文件  
  
execute_plan(action="copy") 使用 shutil.copy2()。  
  
目标文件名发生冲突时，计划会使用编号避免覆盖已有文件。  
  
已有专项测试覆盖：  
  
* RAW/JPG 同号；  
* 文件名模板；  
* 复制模式；  
* 重名安全；  
* 原图保持不变。  
  
4. 原地重命名具备两阶段冲突处理  
  
对于 A→B、B→A 等文件名冲突，执行器先将源文件移动到临时名称，再移动到最终名称。  
  
这可以避免直接覆盖另一张照片。  
  
已有专项测试覆盖换名冲突，并检查了最终文件内容 Hash。  
  
5. 原地重命名不会改变照片身份 Hash  
  
apply_rename_to_db() 根据原 photo ID 更新路径，不会重新创建照片记录。  
  
现有专项测试也检查了：  
  
* 原照片 ID 不变；  
* file_hash 不变；  
* 人工确认记录仍然存在。  
  
这与 Sidecar 以 Hash 为身份键的设计一致。  
  
⸻  
  
三、既有问题复核  
  
BT-IMP-003：RAW/JPG 配对函数仍然扫描全库  
  
原登记：P2，本轮确认对应源码行为仍存在。  
  
涉及：  
  
* app/core/importer.py：第 265–307 行，_merge_pairs()。  
  
此前已登记的问题是：  
  
注释写明只处理本次导入的新照片，但实际 SQL：  
  
SELECT id, path, file_hash  
FROM photos  
WHERE raw_path IS NULL  
  
没有限制本次导入 photo ID。  
  
因此它可能把历史库中尚未配对的 JPG 和 RAW 也进行配对。  
  
本轮重新读取后，未发现这一限制已经补上。  
  
处理方式：  
  
继续保留第 3 轮的 BT-IMP-003，不重复登记。  
  
修复时应使用本次导入的照片 ID 范围，而不是让每次导入都重新扫描整个历史图库。  
  
其他既有问题  
  
第 20 轮的 BT-FS-004、BT-FS-005 仍然需要保留：  
  
* 重链接扩展名集合与实际导入集合不一致；  
* 增量扫描扩展名集合与实际导入集合不一致。  
  
本轮没有发现足以推翻或关闭这两个问题的新证据。  
  
⸻  
  
四、本轮测试覆盖情况  
  
已读取：  
  
* app/core/importer.py  
* app/core/exporter.py  
* app/db.py  
* tools/verify_export.py  
  
没有发现 tools/verify_import.py，因此本轮不将它列为已读取脚本。  
  
tools/verify_export.py 已覆盖：  
  
1. JPG+RAW 成对复制；  
2. 同名文件安全编号；  
3. 原地成对重命名；  
4. 两阶段换名；  
5. 原图 Hash 不变；  
6. 人工确认记录保留；  
7. Sidecar 按 Hash 写回；  
8. 离线照片跳过。  
  
但测试存在一个明确缺口：  
  
虽然测试验证了 RAW 文件确实改名成功，却没有在重命名后查询数据库中的 raw_path，因此没有发现 BT-RAW-001。  
  
建议补充数据库关系检查，而不只是检查磁盘上是否存在两个新文件。  
  
本轮没有实际执行验证脚本，没有进行 Windows 文件锁定、移动硬盘拔插或真实 RAW 文件实机测试。  
  
⸻  
  
五、本轮问题汇总  
  
编号	严重程度	问题  
BT-RAW-001	P2	原地重命名 RAW/JPG 配对文件后没有同步更新数据库 raw_path  
BT-IMP-003	P2，旧问题复核	RAW/JPG 配对仍扫描全库，未限制本次导入  
  
⸻  
  
六、下一轮建议  
  
第 22 轮：应用设置、用户偏好、配置持久化与便携版迁移审查。  
  
重点检查：  
  
1. 便携版配置是否真正保存在预期位置；  
2. 换电脑、移动软件目录后，配置能否正确恢复；  
3. 照片库路径与软件程序路径是否相互独立；  
4. 主题、语言、缩略图设置、识别设置等是否正确持久化；  
5. 配置损坏或缺失时是否有安全默认值；  
6. 设置修改后是否立即生效；  
7. 多窗口和后台线程是否可能读取旧配置；  
8. 升级新版本时是否会意外覆盖用户设置；  
9. 卸载或删除便携版程序时，是否可能误删用户图库；  
10. 首次启动、升级启动和重置设置的行为是否明确。  
  
本轮结束。暂不安排修复，继续积累完整审查清单。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 22 轮：应用设置、用户偏好、配置持久化与 Windows 便携版迁移  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库源码静态审查  
审查视角： 普通用户体验 + Python / SQLite / Windows 便携版代码审查  
本轮结论： 发现 1 个新问题；确认主要设置持久化设计合理；提出 1 项便携版迁移行为待实机验证。  
  
⸻  
  
一、本轮发现的问题  
  
BT-CONFIG-001：第三方服务凭据与普通设置一起以明文保存在 SQLite 数据库中  
  
严重程度：P2  
  
涉及文件：  
  
* app/db.py：第 443–451 行，get_setting()、set_setting()  
* app/ui/settings_page.py：第 884–893 行，高德 Web Key 保存  
* app/ui/settings_page.py：第 1148–1157 行，高德 JS Key 和安全密钥保存  
* app/ui/settings_page.py：第 906–920 行附近，Cloudflare Account ID / Token 保存  
* app/core/site_sync.py：凭据读取和保存函数  
  
源码证据：  
  
set_setting() 直接将设置值写入 SQLite：  
  
INSERT INTO settings(key,value) VALUES(?,?)  
ON CONFLICT(key) DO UPDATE SET value=excluded.value  
  
设置页保存凭据时也直接调用这个接口。  
  
其中涉及：  
  
* 高德 Web API Key；  
* 高德 JS API Key；  
* 高德 securityJsCode；  
* Cloudflare Account ID；  
* Cloudflare API Token。  
  
数据库文件位于：  
  
<照片库>/catalog.db  
  
因此这些凭据与普通设置、照片编目数据保存在同一个 SQLite 文件中。  
  
普通用户可能遇到的情况：  
  
用户可能会：  
  
1. 把照片库整个复制到另一台电脑；  
2. 把数据库备份发送给其他人；  
3. 将照片库目录交给技术人员排查问题；  
4. 将照片库放入没有充分访问控制的共享目录。  
  
如果数据库文件被其他人读取，保存的第三方服务凭据也可能被读取。  
  
尤其是 Cloudflare API Token，其权限可能比普通地图 Key 更敏感。  
  
建议修复方向：  
  
不必改变 SQLite 作为唯一工作数据库的架构，但建议区分普通设置与敏感凭据：  
  
1. 普通偏好继续存 SQLite。  
2. 敏感凭据优先考虑 Windows Credential Manager / DPAPI 等系统保护机制。  
3. 数据库只保存凭据引用或必要状态，不直接保存完整明文 Token。  
4. 如果继续采用 SQLite 保存，应明确提示用户数据库包含第三方服务凭据。  
5. 数据库备份、导出、共享时应明确说明凭据是否包含在内。  
6. 提供清除已保存凭据的明确入口。  
  
建议新增验证：  
  
场景	预期  
保存 Cloudflare Token	重启后仍可使用  
复制 catalog.db	不应直接暴露完整敏感 Token  
备份数据库	用户知道备份包含哪些敏感信息  
更换电脑	能明确区分凭据是否随库迁移  
清除凭据	数据库及凭据存储中的旧值均不再可用  
公开分享数据库	不应无提示地泄露服务凭据  
  
这项问题不影响普通照片管理，但涉及用户的第三方服务账户安全，值得处理。  
  
⸻  
  
二、本轮确认通过的部分  
  
1. 应用设置与照片库位置相互独立  
  
app/paths.py：  
  
def proj_root() -> Path:  
    if getattr(sys, "frozen", False):  
        return Path(sys.executable).resolve().parent  
    return Path(__file__).resolve().parent.parent  
  
打包状态下，程序资产目录以 exe 所在目录为基础。  
  
app/db.py：  
  
def default_library_dir() -> Path:  
    doc = Path.home() / "Documents"  
    return doc / "BirdTraceWin"  
  
默认数据库位置则在用户 Documents 目录下。  
  
这意味着：  
  
* 程序可以放在 D 盘；  
* 照片库可以放在 Documents；  
* 程序目录与照片库不是同一个目录；  
* 更新程序不需要直接替换照片库数据库。  
  
这是正确的便携版设计方向。  
  
2. SQLite 是设置的持久化来源  
  
settings 表通过 key/value 保存设置。  
  
set_setting() 每次更新后立即 commit()。  
  
因此普通设置不依赖程序退出时统一写配置文件，也没有发现必须等关闭软件才保存的普遍风险。  
  
3. 语言和主题可以立即生效  
  
语言变化：  
  
* 保存 lang；  
* 调用 i18n.set_lang()；  
* 重建窗口。  
  
主题变化：  
  
* 保存 theme；  
* 调用 theme.apply_theme()；  
* 重建窗口。  
  
符合设置页对用户的即时生效承诺。  
  
4. 默认拍摄地区和检测灵敏度具有持久化逻辑  
  
默认地区使用 default_region 保存。  
  
检测灵敏度使用 detect_conf 保存。  
  
界面会从数据库恢复之前选择的值。  
  
两项设置都明确说明主要影响新导入的照片，不会错误地承诺自动重算历史识别结果。  
  
5. XMP 写回与星级写回默认关闭  
  
设置页分别读取：  
  
* xmp_writeback；  
* rating_writeback。  
  
两个开关首次开启时均要求用户确认，告知照片文件会被修改。  
  
这一点符合原图默认不动的产品原则。  
  
6. 设置页不会明文回显已保存的 Key  
  
高德和 Cloudflare 凭据输入框采用留空保持现状的方式。  
  
已保存凭据不会直接填入输入框。  
  
用户可以输入新值替换。  
  
这一点降低了设置页面被旁观时直接暴露凭据的风险，但不能替代数据库存储保护。  
  
7. 地图设置与数据包设置各有独立入口  
  
地图设置包括：  
  
* 地图引擎；  
* Web API Key；  
* JS API Key；  
* securityJsCode。  
  
数据包设置包括：  
  
* 自动检查更新；  
* 更新地址；  
* 下载和暂存；  
* 内置数据恢复。  
  
迁徙缓存也单独保存在照片库 migration/ 目录，清除缓存不会删除数据库或照片。  
  
8. 软件升级与照片库分离  
  
packaging/make_release.py 将程序本体、外置模型和数据资产构建到发布目录。  
  
默认数据库仍位于用户 Documents 下。  
  
README 也明确说明：下载新 portable zip 并解压运行，照片库和标注不随软件版本替换。  
  
这一设计有利于持续发布新版本而不破坏用户图库。  
  
9. 公开包和个人包的凭据打包边界有明确区分  
  
packaging/make_release.py：  
  
* 公开包使用 --public；  
* 设置 BT_PUBLIC_BUILD=1；  
* birdtrace.spec 排除本地凭据模块。  
  
这可以避免构建机上的本地凭据意外进入公开发布包。  
  
需要注意：这与 BT-CONFIG-001 是两个不同问题。前者是发布构建隔离，后者是用户运行期间保存的第三方凭据保护。  
  
⸻  
  
三、待实机验证的便携版迁移行为  
  
BT-CONFIG-DESIGN-001：更换程序目录、磁盘和 Windows 用户账户后的迁移体验  
  
目前源码可以确认：  
  
* 程序路径基于 exe 目录；  
* 默认照片库路径基于当前用户的 Documents；  
* --library 可以指定其他照片库目录；  
* 设置保存在各自照片库的数据库中。  
  
但尚未通过真实 Windows 环境验证以下组合：  
  
1. 程序从 D 盘移动到 E 盘；  
2. 照片库保持原位置；  
3. 照片库移动到另一块硬盘；  
4. 用 --library 指向移动后的数据库；  
5. 更换 Windows 用户账户；  
6. Documents 被 OneDrive 重定向；  
7. 新电脑没有原来的程序目录，但保留了照片库；  
8. 照片库位于只读或网络共享目录。  
  
尤其要验证 Windows 用户 Documents 被重定向到 OneDrive 或其他位置时，Path.home() / "Documents" 是否仍然符合用户实际预期。  
  
这项暂不登记为确定缺陷。  
  
⸻  
  
四、专项验证脚本检查  
  
本轮读取：  
  
* tools/verify_site_settings.py  
  
该脚本覆盖：  
  
* 设置页站点标题保存；  
* 网站简介多行保存；  
* 网址规范化；  
* 设置值回填；  
* 构造界面不意外写库；  
* 地图和 Cloudflare 凭据的占位提示；  
* 设置页不提前加载 QtWebEngine。  
  
但没有找到针对全部普通偏好和便携版路径迁移的综合验证脚本。  
  
建议后续补充：  
  
* 默认库目录测试；  
* --library 路径测试；  
* 设置重启恢复测试；  
* 程序目录移动测试；  
* Windows Documents 重定向测试；  
* 凭据备份和迁移测试。  
  
本轮没有实际运行验证脚本，也没有在 Windows 10/11 上进行便携版迁移实测。  
  
⸻  
  
五、本轮问题汇总  
  
编号	严重程度	问题  
BT-CONFIG-001	P2	第三方服务凭据与普通设置一起明文存储于 SQLite  
BT-CONFIG-DESIGN-001	待验证	便携版跨目录、跨磁盘、跨 Windows 用户迁移体验  
  
⸻  
  
六、下一轮建议  
  
第 23 轮：应用启动、窗口生命周期、后台任务、线程与资源释放的综合审查。  
  
重点检查：  
  
1. 启动阶段是否存在阻塞 UI 的耗时任务；  
2. 延迟加载模块是否真正保持懒加载；  
3. 后台任务结束后是否正确释放线程和对象；  
4. 用户快速切页、关闭窗口时是否发生竞态；  
5. 重建主窗口时旧窗口的信号、定时器和线程是否全部断开；  
6. 多次打开地图、查看器、对话框是否积累资源；  
7. 取消操作是否真正停止后台工作；  
8. 退出时是否等待重要数据库和 Sidecar 操作；  
9. 异常退出后再次启动是否可以恢复；  
10. 长时间运行后是否存在不必要的内存增长。  
  
本轮结束。暂不安排修复，继续积累完整审查清单。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 23 轮：应用启动、窗口生命周期、后台任务、线程与资源释放  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / PySide6 / Qt 线程生命周期审查  
本轮结论： 发现 1 个新问题；另有 1 项后台线程退出行为待验证。  
  
⸻  
  
一、本轮发现的问题  
  
BT-LIFE-001：关闭软件时没有停止或等待正在执行的照片导入线程  
  
严重程度：P1  
  
涉及文件：  
  
* app/ui/import_page.py  
    * 第 86–113 行：ImportThread  
    * 第 912–917 行：启动导入线程  
    * 第 919–924 行：取消导入  
* app/ui/main_window.py  
    * 第 640–654 行：closeEvent()  
* app/controller.py  
    * 第 364–376 行：stop_bg_workers()  
  
源码证据：  
  
1. 导入线程有取消接口，但这个接口没有被纳入应用退出流程。  
  
ImportThread 提供：  
  
def request_stop(self):  
    self._stop = True  
  
线程执行时把这个标志传给 import_files()：  
  
stats = import_files(  
    self.lib,  
    self.files,  
    self.mode,  
    self.dest,  
    self.region_id,  
    spot_id=self.spot_id,  
    auto_spot=self.auto_spot,  
    should_stop=lambda: self._stop,  
    progress_cb=...  
)  
  
这说明开发者已经实现了用户主动取消导入的机制。  
  
但它目前主要通过导入页的取消按钮触发。  
  
源码位置：  
  
app/ui/import_page.py  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/import_page.py#L86-L113  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/import_page.py#L912-L924  
  
2. 主窗口关闭时没有调用导入取消接口。  
  
当前 closeEvent() 保存窗口状态、时间线筛选、地图视角，并通知临时识别页收尾。  
  
没有发现：  
  
* 检查 import_thread 是否运行；  
* 调用 import_thread.request_stop()；  
* 等待导入线程结束；  
* 确认正在执行的文件操作已经完成。  
  
源码位置：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/main_window.py#L640-L654  
  
3. 应用退出时的后台任务收尾也没有覆盖导入线程。  
  
AppController.stop_bg_workers() 处理了美学评分线程、连拍分组线程以及 Sidecar 写回，但没有处理 ImportPage.import_thread。  
  
源码位置：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/controller.py#L364-L376  
  
普通用户可能遇到的情况：  
  
用户正在进行：  
  
* 复制数百张照片；  
* 移动数千张照片；  
* 大批量导入并建立数据库记录；  
  
此时直接关闭软件。  
  
由于退出流程没有统一协调导入线程，可能出现：  
  
1. 软件窗口已经关闭，但导入线程仍在执行；  
2. 应用进程退出时，导入操作被中断；  
3. 部分照片已经复制或移动，部分尚未完成；  
4. 数据库记录与目标目录实际文件状态需要重新核对；  
5. 用户下次启动后不确定哪些照片已经成功导入。  
  
特别是移动模式，用户原始目录中的文件可能已经发生变化，因此不能把它简单当作一个无关紧要的后台任务。  
  
建议修复方向：  
  
1. 主窗口关闭时检查导入线程状态。  
2. 如果正在导入，先请求停止。  
3. 允许当前单张照片的文件操作和数据库提交进入安全结束点。  
4. 等待线程结束后再完成应用退出。  
5. 如果用户主动关闭时存在未完成导入，明确告知正在收尾，而不是直接消失。  
6. 不应使用强制终止线程的方式解决。  
7. 退出收尾应避免无限等待，同时对超时情况提供明确处理。  
  
建议专项验证：  
  
测试场景	预期  
导入 100 张照片时关闭软件	安全停止或完成当前照片  
复制模式导入中关闭	已完成文件和数据库记录一致  
移动模式导入中关闭	不出现无法定位的部分移动状态  
大批量导入中关闭	不出现 QThread 销毁告警  
关闭后重新启动	已完成记录不重复导入  
关闭后重新打开导入页	能重新选择未完成的照片  
  
注意：这里登记的是退出流程没有协调导入线程这一源码问题，并不代表每次关闭都会造成数据库损坏。  
  
⸻  
  
二、待验证的后台线程问题  
  
BT-LIFE-DESIGN-001：常用目录自动扫描线程没有纳入统一退出等待  
  
涉及：  
  
* app/controller.py 第 15–42 行：_RootsScanThread  
* app/controller.py 第 45–72 行：控制器初始化  
* app/controller.py 第 85–110 行：启动常用目录扫描  
* app/controller.py 第 364–376 行：退出收尾  
  
当前逻辑：  
  
* 启动 10 秒后安排常用目录扫描；  
* 扫描在线程中执行；  
* 每 10 分钟最多触发一次；  
* _roots_thread 保存线程引用；  
* 扫描结束通过 done 信号回到 UI。  
  
但是 stop_bg_workers() 没有检查 _roots_thread 是否仍在运行，也没有等待它结束。  
  
潜在影响：  
  
如果用户恰好在目录扫描过程中关闭应用，线程可能与控制器一起进入销毁流程。  
  
不过，扫描线程只执行目录增量扫描，不会主动写入照片记录；目前没有证据证明它必然造成数据损坏。  
  
因此先列为待验证项，不登记为确定缺陷。  
  
建议验证：  
  
* 扫描期间关闭窗口；  
* 扫描期间关闭应用进程；  
* 扫描线程尚未结束时再次启动；  
* 确认没有 QThread: Destroyed while thread is still running；  
* 确认不会出现退出时访问已经销毁的 UI 对象。  
  
⸻  
  
三、本轮确认通过的部分  
  
1. 地图页面采用延迟创建  
  
MainWindow._build_ui() 初始化时：  
  
self.pages["map"] = None  
  
首次切换地图页面时才创建 MapPage。  
  
符合地图模块较重、首次使用再加载的设计方向。  
  
2. 页面切换具有隐藏页面清理钩子  
  
switch_to() 在离开旧页面时检查：  
  
hook = getattr(old, "on_page_hidden", None)  
  
存在对应方法才执行。  
  
这使时间线、鸟种页、地图页等能够分别处理离开页面时的清理工作。  
  
3. 页面切换不会重复创建地图页  
  
地图页创建后保存在：  
  
self.pages["map"]  
  
再次切换时复用已有页面。  
  
4. 识别工作采用独立子进程  
  
RecognizeWorker 使用子进程运行识别任务，结果通过 JSON 行协议返回。  
  
避免把主要模型推理工作放在 GUI 主线程。  
  
5. 识别子进程有基本的异常收尾  
  
识别线程的 finally 会关闭标准输入，并尝试等待子进程退出；超时或异常时执行 kill()。  
  
这是必要的资源管理措施。  
  
但识别线程退出时没有被完整等待的问题，已在第 2 轮登记为 BT-DB-006，本轮不重复登记。  
  
6. 美学评分支持协作式停止  
  
AestheticWorker 提供 stop()，并在处理照片循环中检查停止标志。  
  
已经计算的结果会分批提交，结束时也会提交剩余结果。  
  
7. 清晰度计算使用分批任务  
  
SharpnessWorker 使用有限线程池和分批提交方式，不会一次性向线程池提交全部任务。  
  
停止时不再安排新的批次，并提交已经完成的结果。  
  
8. 临时识别页有独立退出钩子  
  
MainWindow.closeEvent() 调用：  
  
tp.on_app_closing()  
  
临时识别页会处理常驻识别子进程和 RAW 解码线程。  
  
这说明新加入的临时识别模块已经考虑到应用关闭时的资源释放。  
  
⸻  
  
四、本轮测试限制  
  
本轮读取了：  
  
* app/main.py  
* app/controller.py  
* app/ui/main_window.py  
* app/core/worker.py  
* app/core/aesthetic_worker.py  
* app/core/sharpness_worker.py  
* app/core/prewarm.py  
* app/ui/import_page.py  
* app/ui/temp_id_page.py  
* app/ui/species_page.py  
* app/ui/timeline/__init__.py  
* app/ui/map_page.py  
  
本轮没有实际运行：  
  
* Windows 关闭窗口压力测试；  
* 正在导入时退出测试；  
* 线程销毁与进程退出测试；  
* 长时间运行内存监控；  
* Qt WebEngine 预热期间退出测试。  
  
因此本报告是源码审查，不是运行测试报告。  
  
⸻  
  
五、本轮问题汇总  
  
编号	严重程度	问题  
BT-LIFE-001	P1	关闭软件时没有停止或等待正在执行的照片导入线程  
BT-LIFE-DESIGN-001	待验证	常用目录扫描线程没有纳入统一退出等待  
  
⸻  
  
六、下一轮建议  
  
第 24 轮：页面与后台任务之间的并发安全、数据刷新、信号连接及异步回调审查。  
  
重点检查：  
  
1. 页面隐藏后，后台任务是否还会更新已经失效的 UI；  
2. 页面刷新期间是否可能收到旧线程回调；  
3. 重建页面或窗口后，是否存在重复信号连接；  
4. deleteLater() 与异步任务回调是否存在生命周期冲突；  
5. 定时器是否可能在页面销毁后继续触发；  
6. 线程池任务是否有明确的取消和完成边界；  
7. 多个页面是否可能同时启动相同后台任务；  
8. 数据库连接是否存在跨线程误用；  
9. 异步任务结果是否可能覆盖更新的数据；  
10. 用户快速切页、快速重复操作时是否出现状态错乱。  
  
继续只审查，不修改代码。全部轮次完成后再统一整理问题清单和修复优先级。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 24 轮：页面与后台任务之间的并发安全、数据刷新、信号连接及异步回调  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库源码静态审查  
审查视角： 普通用户体验 + PySide6 / Qt 异步任务与并发安全审查  
本轮结论： 发现 1 个新问题；确认多个已有异步保护机制有效；未重复登记历史问题。  
  
⸻  
  
一、本轮发现的问题  
  
BT-ASYNC-001：高德 POI 搜索没有请求代际保护，较早返回的搜索结果可能覆盖较新的搜索结果  
  
严重程度：P2  
  
涉及文件：  
  
* app/ui/map_page.py  
    * 第 35–75 行：PoiSearcher  
    * 第 270–310 行：地图选点对话框搜索接入  
    * 第 1238–1265 行：地图页地名搜索接入  
  
源码链接：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/map_page.py#L35-L75  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/map_page.py#L270-L310  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/map_page.py#L1238-L1265  
  
源码证据：  
  
PoiSearcher.search() 只更新一个共享变量：  
  
def search(self, text: str):  
    self._pending = text.strip()  
    if not self._pending:  
        self._debounce.stop()  
        self.results.emit([])  
        return  
    self._debounce.start()  
  
_do_search() 发出网络请求：  
  
url = (  
    f"https://restapi.amap.com/v3/place/text?key={amap_key}"  
    f"&keywords={quote(self._pending)}&offset=8&page=1"  
    f"&extensions=base"  
)  
self._nam.get(QNetworkRequest(QUrl(url)))  
  
但 _on_reply() 收到响应时，没有检查响应对应的搜索请求是否仍然是最新请求：  
  
self.results.emit(self._parse_amap(obj, err))  
  
目前没有看到：  
  
* 搜索请求序号；  
* 当前请求代际号；  
* 响应 URL 与当前搜索关键词的匹配校验；  
* 旧请求取消机制；  
* 清空搜索后丢弃在途响应的保护。  
  
普通用户可能遇到的情况：  
  
例如：  
  
1. 搜索「北京植物园」；  
2. 网络请求已经发出；  
3. 用户马上改搜「奥林匹克森林公园」；  
4. 第二个请求先返回；  
5. 第一个请求后返回。  
  
由于两个响应都会直接发出 results 信号，较早的结果可能覆盖较新的结果。  
  
还有一种情况：  
  
1. 用户发起地点搜索；  
2. 随即清空搜索框；  
3. search() 立即发出空结果；  
4. 之前已经发出的网络请求随后返回；  
5. 旧结果重新填入列表。  
  
这会让用户感觉搜索结果不听当前输入指令。  
  
建议修复方向：  
  
1. 每次搜索递增请求代际号。  
2. 网络请求发出时保存对应代际号。  
3. 响应返回时只接受仍然有效的请求。  
4. 清空搜索框时使之前的请求全部失效。  
5. 如果用户连续输入，允许防抖，但不能让旧响应覆盖新状态。  
6. 错误响应也必须经过相同的代际检查，避免旧错误提示覆盖新搜索状态。  
  
不一定需要强制取消所有网络请求；只要旧请求的响应不会污染当前 UI 状态即可。  
  
建议专项验证：  
  
场景	预期  
连续搜索 A、B，A 后返回	最终只显示 B  
连续搜索 A、B，B 后返回	显示 B  
搜索后立即清空	旧请求返回不能重新填充列表  
搜索 A 后改搜 B，A 返回错误	旧错误不能覆盖 B 的状态  
多次快速输入	防抖和请求代际共同工作  
地图页与选点对话框分别搜索	各自结果不互相污染  
  
⸻  
  
二、本轮确认通过的并发保护机制  
  
1. 鸟种详情页缩略图具有代际保护  
  
app/ui/species_page.py：  
  
* _thumb_gen 保存当前任务代际；  
* 页面隐藏时 _cancel_thumb_job() 递增代际；  
* 同时设置旧任务停止标志；  
* _thumb_ready() 检查返回代际是否仍然有效；  
* 控件销毁后通过 RuntimeError 保护。  
  
这能够防止旧详情页任务回填新页面。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/species_page.py#L235-L280  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/species_page.py#L360-L380  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/species_page.py#L1118-L1138  
  
2. 时间线文件状态扫描具有文件系统代际保护  
  
app/ui/timeline/__init__.py：  
  
* 启动扫描时记录 _fs_gen；  
* 扫描完成时再次比较；  
* 文件系统状态发生变化时，旧结果不会直接回写；  
* 应用退出时设置停止标记；  
* 页面隐藏时记录脏状态，返回页面再刷新。  
  
这对防止旧扫描结果把刚修复的照片重新标记为丢失尤其重要。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/init.py#L580-L630  
  
3. 时间线缩略图使用独立线程池  
  
时间线页面为缩略图和文件状态扫描分别创建线程池，避免文件状态扫描占用缩略图工作线程。  
  
退出时也分别执行停止标记、清理排队任务和等待正在运行的任务。  
  
这比多个模块共享一个全局线程池更容易管理。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/init.py#L45-L135  
  
4. POI 搜索使用单次触发防抖定时器  
  
PoiSearcher 使用 350ms 单次触发定时器。  
  
连续输入时，尚未发出的搜索会被后续输入替换，避免每次按键都直接请求网络。  
  
问题在于已经发出的网络请求仍然需要代际保护，已在 BT-ASYNC-001 登记。  
  
5. 页面自有 Qt 对象的定时器采用 QObject 父子关系  
  
本轮查看的时间线、鸟种页、地图页中，多数定时器以页面或对应对象作为 parent。  
  
这种方式能够让 Qt 对象生命周期与所属页面关联，降低无主定时器长期存在的风险。  
  
⸻  
  
三、本轮没有发现足够证据的新问题  
  
以下方面已检查，但不登记新缺陷：  
  
* 时间线文件状态扫描的旧结果覆盖新状态；  
* 鸟种详情页缩略图回调写入已经重建的控件；  
* 时间线缩略图任务与文件扫描任务互相阻塞；  
* 地图页 POI 搜索器重复创建；  
* 页面重建后重复连接同一组信号；  
* 定时器缺少 QObject 所有者。  
  
这些方面存在明确的保护代码，不能仅凭理论上的并发可能性认定有问题。  
  
⸻  
  
四、本轮测试限制  
  
实际读取：  
  
* app/ui/map_page.py  
* app/ui/timeline/__init__.py  
* app/ui/species_page.py  
* app/ui/main_window.py  
* app/core/aesthetic_worker.py  
* app/core/sharpness_worker.py  
  
本轮没有执行：  
  
* 高德真实网络搜索；  
* 人为延迟网络响应的并发测试；  
* 快速连续搜索压力测试；  
* 页面销毁期间网络响应测试；  
* Qt 信号重复连接运行测试；  
* 长时间运行内存监控。  
  
因此 BT-ASYNC-001 是根据异步请求发出和响应处理代码路径确认的竞态风险，尚未通过真实网络环境复现。  
  
⸻  
  
五、本轮问题汇总  
  
编号	严重程度	问题  
BT-ASYNC-001	P2	高德 POI 搜索缺少请求代际保护，旧响应可能覆盖新结果  
  
⸻  
  
六、下一轮建议  
  
第 25 轮：应用数据刷新、缓存失效、跨页面状态同步与统计口径一致性审查。  
  
重点检查：  
  
1. 修改照片评分后，所有相关页面是否及时更新；  
2. 修改鸟种确认结果后，统计、详情和筛选是否同步；  
3. 修改鸟点、标签、作品集后，各页面缓存是否失效；  
4. 数据签名是否遗漏重要字段；  
5. 删除照片后，内存缓存和磁盘缓存是否正确更新；  
6. 批量操作后是否有页面继续显示旧数据；  
7. 页面隐藏期间收到的数据变化是否能在返回时刷新；  
8. 设置改变后依赖设置的页面是否更新；  
9. 年鉴、鸟种统计、生涯档案是否使用一致的数据口径；  
10. 同一照片在不同功能模块中的状态是否保持一致。  
  
继续只审查，不修改代码。全部审查完成后，再统一整理完整缺陷清单和修复优先级。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 25 轮：应用数据刷新、缓存失效、跨页面状态同步与统计口径一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / SQLite / PySide6 数据一致性审查  
本轮结论： 未发现新的确定性缺陷；复核 1 项历史问题仍需保留。  
  
⸻  
  
一、本轮历史问题复核  
  
BT-SP-001：鸟种页面数据签名没有包含人工确认后的生效鸟种  
  
原严重程度：P2  
  
状态：本轮复核仍未看到明确修复。  
  
涉及：  
  
* app/ui/species_page.py 第 374–389 行；  
* app/ui/species_page.py 第 390–402 行；  
* app/db.py set_species_batch()；  
* app/db.py species_overview()。  
  
当前 _data_sig() 仍然主要使用：  
  
* 照片数量；  
* 鸟点数量；  
* records 数量；  
* 最大 record ID；  
* confidence 汇总；  
* 原始 species_code 数量；  
* 评分和选片状态校验和。  
  
仍没有看到将 confirmed_code 或生效鸟种 eff_code 纳入签名。  
  
人工批量改判只更新确认字段时，旧签名仍可能与新签名相同。  
  
用户影响：  
  
鸟种列表可能暂时保留旧统计，目标鸟种没有及时出现，原鸟种的数量也可能没有及时减少。  
  
这是第 16 轮已登记的问题，本轮不重复编号、不重复计入新增问题。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/species_page.py#L374-L402  
  
⸻  
  
二、本轮跨页面刷新机制审查  
  
1. 主窗口切页时主动刷新目标页面  
  
MainWindow.switch_to()：  
  
* 先处理旧页面的 on_page_hidden()；  
* 切换到目标页面；  
* 调用目标页面 refresh()；  
* 最后保存 last_page。  
  
因此，页面从后台重新显示时，不是单纯恢复旧画面，而是有机会重新读取数据库。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/main_window.py#L470-L505  
  
2. 后台任务完成后只刷新当前可见页面  
  
_refresh_pages() 会：  
  
* 判断导入和识别线程状态；  
* 根据运行状态跳过部分重型页面；  
* 只刷新当前显示页面；  
* 处理 _skip_next_refresh；  
* 更新待复核数量和时间线待定数量角标。  
  
这是一种合理的性能取舍：避免后台任务写库时，隐藏页面同时进行大量查询和重建。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/main_window.py#L507-L545  
  
需要注意：后台任务运行时被跳过的页面，应在用户重新切入时通过 switch_to() 再刷新。本轮没有发现它们永久失去刷新机会的证据。  
  
3. 首页采用直接重建方式  
  
HomePage.refresh() 会清理旧内容并重新构建：  
  
* 每日卡片；  
* 最近照片；  
* 快捷入口；  
* 上手步骤；  
* 待办卡片；  
* 档案入口；  
* 新功能导览。  
  
首页没有使用容易遗漏字段的数据签名缓存。  
  
这使首页数据更新逻辑相对简单。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/home_page.py#L279-L310  
  
4. 生涯页采用直接刷新当前 Tab  
  
LifePage.refresh() 根据当前 Tab 重新构建对应内容：  
  
* 生涯总览；  
* 生涯时间线；  
* 地理足迹；  
* 成就。  
  
没有发现本轮范围内的生涯页数据签名遗漏问题。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/life_page.py#L510-L535  
  
5. 作品集页面直接重新读取数据库  
  
CollectionsPage.refresh() 会检查当前作品集是否仍存在：  
  
* 已删除则回到列表；  
* 仍存在则重新构建详情；  
* 列表模式则重新读取作品集。  
  
没有发现作品集删除后仍永久停留在已删除详情的确定性问题。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/collections_page.py#L120-L150  
  
⸻  
  
三、年度回顾和年鉴刷新审查  
  
1. 年度回顾具有数据签名和惰性缓存失效机制  
  
YearReviewPage.refresh() 会检查：  
  
* 当前年份；  
* 照片数量；  
* 鸟种数量；  
* 新种数量；  
* 精选照片数量；  
* 精选照片 ID 和评分；  
* 鸟种代码与代表照片 Hash；  
* 当前 SQLite 连接的 total_changes。  
  
签名变化时：  
  
* 清空月度统计缓存；  
* 清空地理统计缓存；  
* 清理旧 Tab；  
* 重新构建当前 Tab。  
  
这比仅比较照片数量更全面。  
  
尤其是 total_changes，可以帮助捕捉同一数据库连接上照片数量没有变化的其他写库操作。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/year_review_page.py#L957-L1025  
  
注意： total_changes 是连接级累计值，不是数据库全局版本号。跨线程连接写入时不能单独依赖它。本轮没有找到足够证据证明它已经造成新的用户可见错误，因此不单独登记问题。  
  
2. 年度足迹和月度统计采用惰性计算  
  
_ensure_geo() 和 _ensure_month_stats() 只在需要时计算。  
  
缓存失效后重新计算，而不是每次刷新页面都无条件重算所有内容。  
  
这符合年度回顾模块的性能需求。  
  
3. 年度年鉴切换年份时重新生成文档  
  
YearbookPage.refresh() 会：  
  
* 重新获取可用年份；  
* 保留之前选中的年份；  
* 更新当前年份；  
* 重建年鉴文档；  
* 更新预览；  
* 重新安排缺失缩略图请求。  
  
没有发现切换年份后仍然直接显示上一年度完整文档的确定性问题。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/yearbook_page.py#L208-L249  
  
4. 年鉴缩略图回调有一定的跨年度保护  
  
后台任务只生成缩略图，不直接操作预览控件。  
  
回调返回后通过当前 _doc 查找照片并更新预览。  
  
如果旧任务返回时当前文档已经切换，回调不会直接把旧文档对象写回预览。  
  
不过，目前没有看到明确的年鉴缩略图任务代际号；旧任务可能触发当前文档对同一 Hash 的缓存失效，造成不必要的重绘，但没有足够证据证明它会造成错误显示，因此不登记为缺陷。  
  
⸻  
  
四、时间线和鸟种页缓存审查  
  
1. 时间线签名已经覆盖评分和选片状态  
  
Timeline._data_sig() 包括：  
  
* 照片数量；  
* 路径长度；  
* 鸟种记录数量；  
* 最大记录 ID；  
* confidence 汇总；  
* 连拍组数量；  
* 日期；  
* 连拍折叠状态；  
* 评分校验和；  
* 选片状态校验和。  
  
因此通过查看器或对比页修改评分、保留/拒绝状态后，时间线可以识别这些变化。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/init.py#L266-L325  
  
2. 时间线标签、作品集和鸟点筛选项会在刷新时重新读取  
  
刷新时调用：  
  
* _refresh_tag_filter()；  
* _refresh_col_filter()；  
* _refresh_spot_filter()。  
  
此前第 13 轮登记过时间线签名遗漏标签和作品集关系的问题。本轮看到的处理方式仍然是通过刷新时更新筛选项；但这不等于已经证明所有数据变化都能触发刷新。  
  
因此，BT-TL-001 仍应保留在总清单中，不宣称已修复。  
  
3. 缩略图缓存有档位变化处理  
  
时间线档位改变时会：  
  
* 更新 _tile；  
* 强制刷新；  
* 清空旧档位缩略图缓存；  
* 重新加载对应尺寸。  
  
避免用户调整网格大小后继续使用不合适的旧尺寸缓存。  
  
4. 鸟种详情页评分和选片状态纳入签名  
  
鸟种页签名包含评分与三态选片校验和。  
  
因此查看器、选片和对比模式修改这些字段后，鸟种详情页的星级角标与精选标记有刷新依据。  
  
但人工确认生效鸟种遗漏仍是 BT-SP-001 的独立问题。  
  
⸻  
  
五、统计口径一致性  
  
本轮重点复核了以下原则：  
  
功能	当前观察到的口径  
鸟种照片墙	使用 v.eff_code  
生涯新种	使用有效鸟种记录  
年度新种	使用年度有效鸟种  
年度足迹	按照片与有效鸟种去重  
时间线鸟种筛选	通过有效记录进行筛选  
年度精选	结合评分、选片和美学排序  
静态站鸟种专题	以主鸟记录为入口  
  
目前没有发现本轮范围内新的确定性统计口径错误。  
  
但仍需保留此前登记的：  
  
* BT-LIFE-001：生涯之最统计记录条数而非照片数量；  
* BT-SP-001：人工确认后的有效鸟种没有纳入鸟种页签名；  
* BT-SP-DESIGN-001：连拍折叠时批量改鸟种的作用范围待确认；  
* BT-SITE-DESIGN-001：静态站多鸟种照片的专题归属待确认。  
  
⸻  
  
六、本轮问题汇总  
  
编号	严重程度	状态  
BT-SP-001	P2	历史问题复核仍需保留  
本轮新增	—	0  
  
本轮没有新增确定性缺陷。  
  
⸻  
  
七、测试限制  
  
实际读取：  
  
* app/ui/home_page.py  
* app/ui/life_page.py  
* app/ui/year_review_page.py  
* app/ui/yearbook_page.py  
* app/ui/collections_page.py  
* app/ui/species_page.py  
* app/ui/timeline/__init__.py  
* app/ui/main_window.py  
  
没有实际运行：  
  
* 跨页面刷新自动化测试；  
* 人工确认后鸟种页签名回归测试；  
* 年度回顾缓存失效测试；  
* 年鉴切换年份压力测试；  
* 多线程写库后的跨页面一致性测试；  
* 真实大图库统计对照测试。  
  
本轮结论仍属于静态源码审查。  
  
⸻  
  
八、下一轮建议  
  
第 26 轮：搜索、筛选、排序、分页、批量操作与结果集合边界审查。  
  
重点检查：  
  
1. 搜索条件是否正确组合；  
2. 筛选条件清除后是否恢复完整数据；  
3. 排序和分页是否使用稳定排序；  
4. 批量操作是否严格限定当前选择范围；  
5. 多选跨筛选后是否可能误操作隐藏照片；  
6. 连拍折叠与批量操作是否存在范围歧义；  
7. 删除、移动、导出等操作是否误作用于不可见项目；  
8. 搜索结果数量与实际显示数量是否一致；  
9. 过滤条件跨重启恢复是否正确；  
10. 大图库分页和虚拟网格是否存在遗漏或重复。  
  
继续只审查、不修复。待所有轮次完成后，再统一整理完整问题清单、严重程度和修复顺序。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 26 轮：搜索、筛选、排序、分页、批量操作与结果集合边界  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / SQLite / PySide6 数据边界审查  
本轮结论： 新发现 1 个 P2 问题；复核 1 项历史设计疑问。  
  
⸻  
  
一、本轮新增问题  
  
BT-SELECT-001：时间线多选集合没有在照片被其他页面移除后清理失效 ID  
  
严重程度：P2  
  
涉及文件：  
  
* app/ui/timeline/__init__.py  
* app/ui/timeline/select_bar.py  
  
源码链接：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/init.py#L79-L90  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/init.py#L301-L335  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/select_bar.py#L117-L168  
  
源码证据：  
  
时间线使用独立集合维护选中状态：  
  
self._selected: set[int] = set()  
  
刷新时会重新获取数据库照片、重建可见照片集合和网格，但没有看到在刷新过程中把已经不存在的照片 ID 从 _selected 中清理。  
  
同时，_sync_sel_ui() 直接使用：  
  
n = len(self._selected)  
  
显示选中数量。  
  
批量操作也直接读取 _selected，例如：  
  
ids = sorted(self._selected)  
  
用户可能遇到的场景：  
  
1. 用户在时间线进入多选模式，选择了若干照片。  
2. 用户切换到其他页面。  
3. 在其他页面将其中一张照片从 BirdTrace 移除。  
4. 用户返回时间线，页面重新刷新。  
5. 已删除照片的 ID 仍可能留在 _selected。  
6. 工具栏选中数量仍可能包含这张已经不存在的照片。  
  
后续批量操作可能继续携带这个失效 ID。  
  
虽然数据库操作通常不会因此误删其他照片，但用户看到的选中数量和实际图库内容不一致，批量操作范围也会出现不必要的歧义。  
  
建议修复方向：  
  
* 刷新时检查 _selected 中的 ID 是否仍存在于 photos。  
* 清理已经不存在的 ID。  
* 同步更新对应网格选中状态和工具栏数量。  
* 如果清理后选区为空，正确更新批量按钮状态。  
* 不要在普通筛选刷新时无条件清空所有隐藏选择，因为跨筛选保留选择仍是需要产品确认的行为。  
  
建议专项验证：  
  
场景	预期  
时间线选中照片 A，切到其他页移除 A	返回后 A 不再计入选中数量  
时间线选中 A、B，其他页移除 A	返回后只保留 B  
其他页面移除全部已选照片	返回后选中数量为 0  
选区中有失效 ID 时执行批量操作	不应把失效 ID 计入成功数量  
普通筛选变化	不应意外清除仍然有效的隐藏选择  
  
⸻  
  
二、历史设计疑问复核  
  
BT-TL-DESIGN-001：切换筛选条件后，隐藏照片是否继续保留在多选集合中  
  
状态：仍需产品决定；本轮进一步确认存在不同操作口径。  
  
涉及：  
  
* app/ui/timeline/__init__.py  
* app/ui/timeline/select_bar.py  
  
当前代码表现：  
  
1. _selected 独立于当前筛选结果保存。  
2. 切换筛选后，_visible_ids 和 _visible_order 重新计算。  
3. 普通筛选刷新没有统一清空 _selected。  
4. 打星、改标记、移除、批量改鸟种等操作直接使用完整 _selected。  
5. 但是「对已选照片过片」的 _open_cull_sel() 会先按照当前 _visible_order 过滤选区。  
  
关键代码：  
  
order = list(getattr(self, "_visible_order", [])  
             or self._order_ids or [])  
ids = [p for p in order if p in self._selected] \  
    if order else sorted(self._selected)  
  
因此，同一个多选集合在不同功能中可能有不同作用范围：  
  
操作	实际使用范围  
打星	完整 _selected  
修改选片标记	完整 _selected  
批量移除	完整 _selected  
批量改鸟种	完整 _selected  
批量分享	完整 _selected  
过片已选照片	当前可见顺序中属于选区的照片  
  
普通用户可能产生的困惑：  
  
用户在筛选条件 A 下选中照片，再切换到筛选条件 B。如果隐藏选择仍然保留，用户可能认为当前选中的照片就是工具栏显示的全部照片，但某些批量操作实际会作用于隐藏选择。  
  
过片功能又采用了不同范围。  
  
这并不一定是错误：跨筛选累积选择也可能是有意设计。但不同操作必须有清晰一致的提示。  
  
建议产品先确定一个原则：  
  
* 方案 A：筛选变化时清除不再可见的选择。  
* 方案 B：跨筛选保留选择，但工具栏明确区分「当前可见选中」和「全部已选」，每个批量操作都明确说明作用范围。  
* 方案 C：保留跨筛选选择，但所有批量操作统一使用完整选区，并明确提示隐藏选择数量。  
  
我倾向于 B：对于大量照片管理软件，保留跨筛选选择有实际价值，但必须让用户知道自己到底选中了哪些照片。  
  
本项不作为新增确定性缺陷登记。  
  
⸻  
  
三、筛选逻辑检查  
  
1. 六维筛选采用交集关系  
  
检查了：  
  
* 评分；  
* 选片状态；  
* 标签；  
* 作品集；  
* 鸟点；  
* 识别置信度。  
  
这些筛选依次缩小照片集合，整体是 AND 关系。  
  
例如：  
  
「4 星以上 + 保留 + 某标签 + 某作品集」  
  
意味着照片必须同时满足这些条件。  
  
没有发现筛选条件之间意外变成 OR 的证据。  
  
源码：  
  
https://github.com/passant2000/birdtrace-win/blob/v1.0.0-test13/app/ui/timeline/filters.py#L322-L390  
  
2. 未评星和未标记使用独立语义  
  
* 未评星：评分为空或 0；  
* 未标记：选片状态为空；  
* 无识别：主鸟种置信度为空。  
  
没有把未评星与拒绝片混为一谈，也没有把未标记与待定片混为一谈。  
  
符合用户实际整理照片的工作流。  
  
3. 置信度筛选使用明确阈值  
  
* 低置信：低于 0.5；  
* 50% 以上：大于等于 0.5；  
* 80% 以上：大于等于 0.8；  
* 无识别：主鸟种置信度为空。  
  
这些区间有重叠是有意的分档筛选，不是互斥分类。  
  
4. 标签、作品集筛选采用集合过滤  
  
先批量查询关联照片 ID，再过滤时间线数据，避免逐张查询关系表。  
  
没有发现明显的 N+1 查询问题。  
  
⸻  
  
四、排序、日期范围与过片集合  
  
1. 导出查询具有稳定的次级排序  
  
app/core/exporter.py 的 select_range() 使用：  
  
ORDER BY taken_at, v.photo_id  
  
同一拍摄时间下以照片 ID 作为次级排序，避免只按时间排序时顺序不稳定。  
  
2. 时间线显示顺序与连拍折叠分离  
  
时间线先形成未折叠的照片集合：  
  
* _visible_ids  
* _visible_order  
  
然后再执行连拍折叠。  
  
因此：  
  
* 全选基于实际照片；  
* 过片可按完整照片顺序进行；  
* 连拍封面不代表只选择封面照片。  
  
这套设计总体合理。  
  
3. 日期范围选择有独立处理  
  
时间线提供：  
  
* Shift 范围选择；  
* 按日期选择；  
* 日期范围追加选择；  
* 取消对话框后保持原选择。  
  
此前的 tools/verify_timeline_select.py 已包含相应测试场景，但本轮没有执行。  
  
⸻  
  
五、批量操作边界检查  
  
本轮重点检查了：  
  
* 批量打星；  
* 批量选片标记；  
* 批量移除；  
* 批量改鸟种；  
* 批量分享；  
* 批量添加作品集；  
* 批量设置鸟点；  
* 批量重识别；  
* 批量 XMP 写回；  
* 过片。  
  
大部分操作都明确接收照片 ID 集合，而不是直接操作当前页面的所有数据。  
  
批量移除有确认对话框，且明确说明不会删除原始照片文件。  
  
批量改鸟种通过 set_species_batch() 统一处理，而不是让 UI 自己逐条修改记录。  
  
没有发现本轮范围内新的、确定会误操作未选中照片的缺陷。  
  
⸻  
  
六、分页和虚拟网格检查  
  
本轮检查了时间线的虚拟网格结构：  
  
* 按月份建立数据块；  
* 通过滚动位置更新可见区；  
* 只物化视口附近的照片项；  
* 通过 _visible_order 保存完整照片顺序；  
* 重建时保留滚动位置；  
* 旧缩略图请求在刷新时失效；  
* 缩略图档位改变时清理旧档位缓存。  
  
没有发现明确的分页漏项、重复显示或只加载当前屏幕数据却错误计算全选范围的问题。  
  
用户已经完成过 5 万张图库实测，本轮也没有发现足以推翻这一实际测试结果的源码证据。  
  
⸻  
  
七、本轮问题汇总  
  
编号	严重程度	问题  
BT-SELECT-001	P2	其他页面移除照片后，时间线多选集合可能残留失效 ID  
BT-TL-DESIGN-001	待确认	跨筛选隐藏选择的保留规则，以及不同批量操作的范围一致性  
  
⸻  
  
八、测试限制  
  
实际读取：  
  
* app/ui/timeline/filters.py  
* app/ui/timeline/select_bar.py  
* app/ui/timeline/actions.py  
* app/ui/timeline/__init__.py  
* app/core/exporter.py  
* tools/verify_timeline_select.py  
* tools/verify_batch_ops.py  
  
本轮没有执行：  
  
* 时间线跨页面删除后的多选回归测试；  
* 五万张图库真实筛选和批量操作；  
* 全部六维筛选组合测试；  
* 连拍折叠状态下的全选测试；  
* 导出文件数量与查询结果数量对照；  
* 过片和批量操作的交叉范围测试。  
  
⸻  
  
九、下一轮建议  
  
第 27 轮：照片导入后的元数据补全、后台队列调度、任务重试与失败恢复审查。  
  
重点检查：  
  
1. 导入完成后 EXIF、缩略图、视频时长等任务是否正确入队；  
2. 任务失败后是否有明确重试策略；  
3. 重复触发是否产生重复任务；  
4. 任务状态是否可能永久停留在处理中；  
5. 取消操作是否能正确停止后续处理；  
6. 批量任务中途失败是否会留下不一致状态；  
7. 任务队列是否能在重启后恢复必要工作；  
8. 文件已经离线时是否会产生无意义的重复任务；  
9. 后台任务完成后是否正确通知相关页面；  
10. 任务失败是否能让普通用户知道原因并找到补救入口。  
  
继续只审查，不修改代码。全部审查完成后再统一制定修复计划。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 27 轮：照片导入后的元数据补全、后台队列调度、任务重试与失败恢复  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / PySide6 / SQLite 后台任务审查  
本轮结论： 新发现 1 个 P2 问题；其他主要队列机制总体合理。  
  
⸻  
  
一、本轮新增问题  
  
BT-QUEUE-001：视频时长成功但首帧缩略图生成失败后，没有重新生成缩略图的队列入口  
  
P2  
  
涉及文件：  
  
* app/controller.py  
* app/core/video.py  
* app/media.py  
  
源码链接：  
  
* controller.py：视频后处理队列  
* video.py：视频时长探测和抽帧  
* media.py：缩略图生成  
  
源码证据：  
  
视频队列的 SQL 查询条件是：  
  
WHERE p.is_video=1 AND (p.duration IS NULL)  
  
也就是说，只有时长尚未写入数据库的视频才会进入队列。  
  
处理过程中：  
  
dur = probe_duration(row["path"], timeout_ms=8000)  
if dur:  
    self.win.lib.conn.execute(  
        "UPDATE photos SET duration=? WHERE id=?",  
        (dur, row["id"]))  
    self.win.lib.conn.commit()  
  
随后才尝试生成首帧：  
  
img = extract_frame(  
    row["path"],  
    at_ms=int((dur or 0.5) * 500),  
    timeout_ms=8000  
)  
  
只有 img 成功取得后才保存 256px 和 512px 缩略图。  
  
问题在于：时长一旦成功写入，下一次队列查询就不会再选择这条视频。  
  
如果时长成功，但抽帧失败：  
  
1. duration 已经有值；  
2. 缩略图文件没有生成；  
3. 当前会话的 _vid_done 也已经记录该视频；  
4. 下一轮 SQL 查询排除该视频；  
5. 下次启动软件时，duration IS NULL 条件仍然不成立；  
6. 因此视频不会自动再次尝试生成缩略图。  
  
这不是单纯的本次任务延迟，而是缺少持久化的缩略图补全条件。  
  
普通用户可能遇到的情况：  
  
* 视频可以正常进入图库；  
* 视频时长也能正常显示；  
* 但时间线或其他照片墙一直没有视频封面；  
* 即使关闭并重新打开 BirdTrace，也不会自动补生成。  
  
对于以照片和视频共同归档为目标的图库，这会造成不完整的视觉浏览体验。  
  
建议修复方向：  
  
不要单纯依靠 duration IS NULL 判断视频后处理是否完成。  
  
建议把时长和缩略图作为两个独立的补全状态：  
  
* 时长缺失：需要探测时长；  
* 缩略图缺失：需要抽取首帧；  
* 时长已经存在但缩略图缺失：仍然需要进入缩略图队列；  
* 视频文件离线：暂缓处理，等待文件重新可用；  
* 抽帧失败：记录失败原因和重试条件，避免无限快速重试。  
  
缩略图是否存在可以通过 file_hash 对应的缓存文件检查，不一定需要新增数据库字段。  
  
如果考虑大量视频，建议采用限次重试或延迟重试，避免坏视频反复占用处理资源。  
  
建议专项验证：  
  
场景	预期  
时长和首帧都成功	两项数据都完整  
时长成功、首帧失败	以后仍有补生成机会  
首帧第一次失败、第二次成功	自动补全缩略图  
时长成功后关闭并重启软件	仍能检查缺失缩略图  
视频暂时离线	不永久标记为处理完成  
视频文件损坏	有明确失败状态，不无限循环  
视频已有完整缓存	不重复抽帧  
  
⸻  
  
二、导入后的元数据补全机制  
  
1. 普通图片导入时直接读取 EXIF  
  
app/core/importer.py 的导入流程会：  
  
* 获取文件 Hash；  
* 获取文件大小和修改时间；  
* 读取 EXIF；  
* 获取宽高；  
* 写入照片记录；  
* 写入 EXIF 表；  
* 根据 GPS 自动挂载鸟点；  
* 生成 512px 缩略图。  
  
视频则单独标记 is_video=1，不通过普通图片解码生成缩略图。  
  
这符合普通图片和视频采用不同解码方式的设计。  
  
2. 文件自带星级在导入后补入数据库  
  
导入流程保存文件自带星级，Sidecar 回填之后再执行 apply_file_ratings()。  
  
这样能够保证已有 Sidecar 人工评分优先于文件中的星级。  
  
随后逐张标记 Sidecar dirty。  
  
这一顺序符合项目既定的 DB + Sidecar 设计，不建议改变其基本原则。  
  
3. RAW/JPG 配对在导入后统一执行  
  
导入完成后调用 _merge_pairs()。  
  
此前第 3 轮登记的 BT-IMP-003 仍需保留：配对函数扫描范围与“只处理本批”的注释不一致。  
  
第 21 轮已经复核该问题仍存在，本轮不重复登记。  
  
⸻  
  
三、识别任务队列和失败重试  
  
1. 识别任务通过数据库状态决定是否待处理  
  
pending_photo_ids() 的核心条件：  
  
WHERE r.id IS NULL  
AND p.rec_fail < 3  
AND IFNULL(p.is_video,0)=0  
  
这意味着：  
  
* 已有识别记录的照片不重复识别；  
* 失败次数达到上限的照片不自动重试；  
* 视频不会进入普通鸟种识别队列。  
  
符合当前产品定位。  
  
2. 识别失败有次数上限  
  
RecognizeWorker 遇到子进程返回失败时调用 bump_rec_fail()。  
  
子进程崩溃时，对尚未收到结果的任务逐个增加失败计数，然后重新启动子进程继续处理剩余待识别照片。  
  
这避免单张损坏图片或一次子进程异常导致整个识别队列直接丢失。  
  
3. 识别结果由主线程所在的 QThread 写入数据库  
  
识别推理运行在独立子进程，结果通过 JSON 行协议返回。  
  
数据库写入由 RecognizeWorker 所在线程完成，而不是让识别子进程直接操作 SQLite。  
  
这是合理的隔离方式。  
  
4. 导入与识别并行调度  
  
导入进度回调会尝试调用 start_recognition()。  
  
如果识别线程已经运行，就不会重复创建识别线程；识别 worker 在当前波次结束后重新查询 pending_photo_ids()，拾取新导入的照片。  
  
这种波次机制可以让识别和导入并行进行。  
  
注意： 第 2 轮 BT-DB-006 关于识别线程退出时没有等待的问题仍需保留，本轮没有重新登记。  
  
⸻  
  
四、美学评分和清晰度评分队列  
  
1. 美学评分支持中断后保留已完成结果  
  
AestheticWorker：  
  
* 从数据库读取待评分照片；  
* 逐张处理；  
* 每 20 张提交一次；  
* 停止时提交尾批；  
* 结束后发出 finished_all。  
  
模型文件缺失时也会发出完成信号，避免 UI 永久停留在处理中状态。  
  
AestheticScorer.score_file() 对图片解码和模型推理异常分别进行了捕获，返回 None，因此单张图片无法解码不会直接中断整个评分循环。  
  
2. 清晰度评分使用分片任务池  
  
SharpnessWorker：  
  
* 只处理传入照片 ID；  
* 先检查鸟种框是否可解析；  
* 使用线程池计算；  
* 分片提交任务；  
* 停止后不再提交新片；  
* 已完成结果分批提交；  
* 最后统一提交尾批。  
  
相比一次性提交全部照片，这种方式更容易控制取消时的工作量。  
  
不过，线程池中已经提交的小片仍然会完成，属于当前实现的协作式取消语义。  
  
3. 美学和清晰度评分没有发现新的确定性队列错误  
  
本轮没有发现：  
  
* 已完成照片无限重复进入评分队列；  
* 单张普通图片解码失败导致整个队列停止；  
* 已提交的评分结果完全丢失；  
* 清晰度任务错误地处理没有有效鸟种框的照片。  
  
⸻  
  
五、增量扫描与失败恢复  
  
scan_increment() 主要生成候选清单，不直接自动覆盖数据库。  
  
目前区分：  
  
* 新文件；  
* 疑似移动或改名；  
* 内容变化；  
* 仅文件元数据变化；  
* 未变化。  
  
对于疑似移动和改名，用户需要确认后才执行重链接。  
  
对于内容变化，不自动覆盖原照片记录。  
  
这符合“人工确认优先于自动处理”的原则。  
  
既有问题仍需保留：  
  
* BT-FS-005：增量扫描没有覆盖 RAW 和视频；  
* BT-FS-003：按同名兼容重链接后未更新数据库 Hash；  
* BT-FS-004：重链接扩展名白名单不完整。  
  
本轮没有重复登记。  
  
⸻  
  
六、视频队列以外的任务调度观察  
  
1. 常用目录自动扫描  
  
常用目录扫描采用独立线程，且会避开导入、识别任务正在运行的时段。  
  
每十分钟最多实际扫描一次。  
  
没有发现扫描线程重复启动的确定性问题。  
  
2. Sidecar 写出会让路给导入和识别  
  
_flush_sidecars_tick() 会检查：  
  
* 是否存在 dirty 目录；  
* 识别线程是否正在运行；  
* 导入线程是否正在运行。  
  
条件允许时才执行 Sidecar 写出。  
  
写出失败会保留 dirty 标记。  
  
符合项目既定的 Sidecar 镜像机制。  
  
3. 退出时的线程收尾问题仍需保留  
  
* BT-DB-006：识别线程退出未等待；  
* BT-LIFE-001：导入线程退出未停止和等待；  
* BT-LIFE-DESIGN-001：常用目录扫描线程未纳入统一退出等待。  
  
本轮不重复登记。  
  
⸻  
  
七、本轮问题汇总  
  
编号	严重程度	问题  
BT-QUEUE-001	P2	视频时长成功但首帧缩略图失败后，缺少再次生成的队列入口  
  
⸻  
  
八、测试限制  
  
实际读取：  
  
* app/core/importer.py  
* app/ui/import_page.py  
* app/core/worker.py  
* app/core/aesthetic_worker.py  
* app/core/sharpness_worker.py  
* app/core/scan.py  
* app/core/video.py  
* app/media.py  
* app/controller.py  
* app/ai/aesthetic.py  
* app/db.py  
  
本轮没有执行：  
  
* 真实视频解码和抽帧失败模拟；  
* 损坏视频与离线视频恢复测试；  
* 子进程连续崩溃测试；  
* 识别失败三次后的人工恢复测试；  
* 大量图片导入期间的队列压力测试；  
* 美学评分中途断电测试；  
* 清晰度评分中途取消测试；  
* 视频缩略图缓存文件删除后的恢复测试。  
  
本轮结论属于静态源码审查，不代表上述测试已经通过。  
  
⸻  
  
九、下一轮建议  
  
第 28 轮：数据迁移、数据库约束、事务边界、删除级联与备份恢复的专项复核。  
  
重点检查：  
  
1. 各迁移版本是否能从旧版本逐级升级；  
2. 中途迁移失败是否能恢复；  
3. 迁移是否可能重复执行；  
4. 数据库约束是否与实际业务操作一致；  
5. 外键是否在所有线程连接中生效；  
6. 删除照片时是否清理全部关联数据；  
7. 批量写入是否具有正确事务边界；  
8. 备份文件是否能独立恢复；  
9. 数据库和 Sidecar 恢复时是否存在优先级冲突；  
10. 旧版本数据库升级到 v1.0 后是否有数据丢失风险。  
  
继续只审查、不修复。待全部轮次结束后，再统一整理问题总表、严重程度和修复顺序。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 28 轮：数据库迁移、事务边界、数据约束、删除级联与备份恢复  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / SQLite 数据库工程审查  
本轮结论： 新发现 1 个 P2 问题；另有多项历史问题复核，继续保留原编号。  
  
⸻  
  
一、本轮新增问题  
  
BT-DB-008：标签和作品集关联表的迁移检查不完整，部分迁移状态可能永久遗留  
  
P2  
  
涉及文件：  
  
* app/db.py  
* Library._migrate()  
  
源码位置：  
  
* db.py：标签与作品集迁移  
  
源码证据：  
  
标签迁移采用如下判断：  
  
if not self.conn.execute(  
        "SELECT 1 FROM sqlite_master WHERE type='table' "  
        "AND name='tags'").fetchone():  
    self.conn.execute("CREATE TABLE tags(...)")  
    self.conn.execute("CREATE TABLE photo_tags(...)")  
  
作品集迁移也采用相同结构：  
  
if not self.conn.execute(  
        "SELECT 1 FROM sqlite_master WHERE type='table' "  
        "AND name='collections'").fetchone():  
    self.conn.execute("CREATE TABLE collections(...)")  
    self.conn.execute("CREATE TABLE collection_photos(...)")  
  
这里判断的是主表是否存在，却没有分别检查关联表是否存在。  
  
可能出现的故障过程：  
  
假设某次升级过程中：  
  
1. tags 表创建成功；  
2. photo_tags 表尚未创建；  
3. 软件在两条 SQL 之间异常退出；  
4. 下次启动时，迁移检查发现 tags 已存在；  
5. 整个标签创建分支被跳过；  
6. 缺失的 photo_tags 不会自动补建。  
  
作品集的 collections 和 collection_photos 也存在相同结构。  
  
这属于迁移代码本身的恢复缺口。虽然需要出现部分迁移状态才会触发，但一旦发生，后续启动不会自动修复。  
  
普通用户影响：  
  
可能出现标签或作品集页面报数据库表不存在的错误，而重新启动软件无法解决。  
  
建议修复方向：  
  
* 主表和关联表分别检查；  
* 每张表单独采用 CREATE TABLE IF NOT EXISTS；  
* 检查已有表的必要字段和外键结构；  
* 对迁移完成情况进行明确验证；  
* 最好将一组相关表的创建放在同一个可回滚事务中。  
  
专项验证建议：  
  
分别构造以下数据库状态：  
  
数据库状态	预期  
两张表都不存在	自动创建两张表  
两张表都存在	正常启动  
只有 tags 存在	自动补建 photo_tags  
只有 photo_tags 存在	检查并妥善处理异常结构  
只有 collections 存在	自动补建 collection_photos  
只有 collection_photos 存在	检查并妥善处理异常结构  
迁移中途异常后再次启动	能够继续完成迁移  
  
⸻  
  
二、数据库迁移事务边界复核  
  
1. 迁移过程没有形成完整的原子事务  
  
Library.__init__() 的顺序是：  
  
1. executescript(SCHEMA)  
2. _migrate()  
3. commit()  
  
但 _migrate() 内部还存在：  
  
* executescript() 重建视图；  
* _dedupe_records() 自己提交；  
* _refresh_species_pinyin_if_stale() 自己提交。  
  
这意味着整个迁移过程不是一个统一的原子事务。  
  
SQLite 的 DDL 操作本身可以参与事务，但 executescript() 有独立的事务处理语义，不能简单地把最外层的 commit() 理解为整个迁移过程的原子保证。  
  
审查判断：  
  
部分迁移成功、后续步骤失败时，数据库可能已经保留前面完成的变更。  
  
由于多数列迁移都有字段存在检查，重新启动通常可以继续补齐；但这不等于所有迁移步骤都具备完整回滚能力。  
  
这与第 1 轮 BT-DB-001 的迁移前备份问题相互关联，本轮不重复登记。  
  
2. 迁移采用结构检查，而不是统一版本迁移记录  
  
目前主要通过：  
  
* PRAGMA table_info()  
* sqlite_master  
* CREATE INDEX IF NOT EXISTS  
* 表和字段是否存在  
  
判断是否需要迁移。  
  
这种方式有优点：许多增量迁移天然具备幂等性，不必依赖单一版本号。  
  
但缺少统一迁移记录时，后续维护者不容易直接判断：  
  
* 哪些迁移已经完整执行；  
* 哪些迁移只执行了一半；  
* 哪些旧库结构需要特殊兼容；  
* 某个版本升级究竟完成到哪一步。  
  
建议考虑迁移版本记录或迁移完成标记，但不必为了形式而推翻当前增量迁移结构。  
  
⸻  
  
三、SQLite 外键约束复核  
  
BT-DB-004 历史问题复核：仍然存在  
  
原编号继续保留，不重复登记。  
  
源码：  
  
* db.py：SCHEMA 中的外键设置  
* db.py：线程本地连接  
  
初始化 SQL 中存在：  
  
PRAGMA foreign_keys=ON;  
  
但线程本地连接创建时只设置：  
  
conn.row_factory = sqlite3.Row  
conn.execute("PRAGMA busy_timeout=30000")  
  
没有对新连接执行：  
  
PRAGMA foreign_keys=ON;  
  
SQLite 的外键约束是连接级设置，不会自动继承其他连接的配置。  
  
因此 UI 线程初始化时启用外键，不代表导入线程、识别线程等新连接也启用了外键。  
  
影响：  
  
某些依赖外键约束保护的数据关系，在不同线程中可能表现不一致。  
  
建议在连接创建函数中统一配置，并通过多个独立线程连接执行 PRAGMA foreign_keys 验证。  
  
⸻  
  
四、照片删除与关联数据清理  
  
BT-FS-001 历史问题复核：仍然存在  
  
源码：  
  
* db.py：quarantine 表定义  
* db.py：remove_photo  
  
quarantine.photo_id 引用 photos.id，但没有 ON DELETE CASCADE。  
  
remove_photo() 显式删除：  
  
* records  
* exif  
* photo_tags  
* collection_photos  
* photos  
  
但没有清理 quarantine 历史记录。  
  
因此，若该连接真正启用了外键约束，曾进入隔离区又恢复的照片，在再次从鸟迹移除时可能遇到外键约束错误。  
  
若该连接没有启用外键约束，则又可能留下孤立的 quarantine 记录。  
  
这是同一问题的两种表现，原 BT-FS-001 继续保留。  
  
其他关联关系  
  
本轮检查了以下关系：  
  
* records → photos  
* exif → photos  
* photo_tags → photos/tags  
* collection_photos → photos/collections  
* quarantine → photos  
  
标签和作品集关联表的删除级联定义合理。  
  
remove_photo() 也显式删除了主要照片关联记录。  
  
但由于外键设置存在连接级问题，不能仅凭 DDL 中写了 ON DELETE CASCADE 就认定所有线程中的级联行为都得到保障。  
  
⸻  
  
五、批量事务与写入一致性  
  
本轮检查的重点是确认多条数据库写入是否具备合理的提交边界。  
  
1. 迁移中的历史记录去重  
  
_dedupe_records() 在删除重复识别记录后会提交。  
  
这意味着迁移其他步骤失败时，去重结果可能已经保存。  
  
它本身不是错误，但说明迁移不具备整体原子性。  
  
2. 照片移入隔离区  
  
隔离操作包含：  
  
* 文件移动；  
* 更新照片路径；  
* 更新选片状态；  
* 新增 quarantine 历史；  
* 标记 Sidecar dirty；  
* 提交数据库。  
  
文件系统操作和 SQLite 事务无法天然组成一个原子事务。  
  
因此，文件移动成功而数据库提交失败时，仍需考虑恢复路径。  
  
这一点需要结合具体异常注入测试确认。本轮没有足够证据证明存在一个新的、必然发生的数据丢失缺陷，因此不新增编号。  
  
3. 作品集清单导入  
  
collections_import_json() 采用统一提交和异常回滚。  
  
其注释明确承诺中途失败不留下半截作品集。  
  
这是合理的事务处理方式。  
  
4. 单张照片删除  
  
remove_photo() 在删除数据库关联记录和照片记录后提交，再清理缩略图缓存。  
  
数据库提交与缓存删除分离是合理的：缓存属于可重建数据，缓存删除失败不应反过来破坏数据库记录。  
  
⸻  
  
六、备份与恢复机制复核  
  
BT-DB-001 历史问题复核：仍然存在  
  
源码：  
  
* main.py：启动顺序  
* db.py：迁移实现  
  
启动时先构造 Library，其构造函数已经执行：  
  
* SCHEMA；  
* _migrate()；  
* 历史记录去重；  
* 拼音数据刷新。  
  
随后主程序才执行鸟种数据包应用和鸟种表刷新，最后才调用 maybe_backup()。  
  
因此，自动备份并不是迁移前备份。  
  
这是第 1 轮已经登记的问题，本轮确认仍需保留。  
  
BT-DB-002 历史问题复核：仍然存在  
  
源码：  
  
* db.py：maybe_backup  
  
备份文件名仍然只有分钟精度：  
  
stamp = time.strftime("%Y%m%d-%H%M")  
dst = bdir / f"catalog-{stamp}.db"  
  
同一分钟内强制备份可能使用相同文件名，导致后一次备份覆盖前一次。  
  
原编号保留。  
  
BT-DB-003 历史问题复核：仍然存在  
  
maybe_backup() 失败时只打印：  
  
print(f"backup failed: {e}")  
  
并返回 None。  
  
设置页 _backup_now() 只在返回成功路径时弹出完成提示，没有明确的失败提示。  
  
普通用户可能无法判断手动备份是否真正完成。  
  
原编号保留。  
  
数据库损坏恢复能力  
  
BT-DB-005 继续保留。  
  
本轮仍未发现完整的：  
  
* 数据库完整性检查；  
* 损坏数据库隔离；  
* 用户选择备份恢复；  
* 恢复前保留当前数据库；  
* 恢复后再次执行完整性验证。  
  
SQLite WAL 和 Backup API 能够提供重要的崩溃恢复与一致性备份能力，但不能代替用户可操作的损坏恢复流程。  
  
备份本身的优点  
  
maybe_backup() 使用 SQLite Connection.backup()，而不是直接复制 catalog.db 文件。  
  
这是正确方向，尤其是在 WAL 模式下。  
  
备份文件也有最近 7 份的保留机制。  
  
但本轮没有实际执行备份恢复测试，因此不能确认每份备份都能独立恢复。  
  
⸻  
  
七、本轮通过项  
  
1. 使用 SQLite WAL 模式。  
2. 使用 SQLite Backup API，而非简单复制主数据库文件。  
3. 数据库连接采用线程本地方式，避免直接跨线程共享同一个 SQLite Connection。  
4. 多数字段迁移前会检查字段是否存在。  
5. 索引创建使用 IF NOT EXISTS。  
6. v_records 视图会检查缺失字段并重建。  
7. 作品集清单导入采用统一提交和异常回滚。  
8. 删除照片时明确清理主要关联数据。  
9. 删除照片不会删除用户原始照片文件。  
10. 缩略图属于可重建缓存，不与数据库核心记录混为一谈。  
  
⸻  
  
八、本轮问题总表  
  
编号	严重程度	本轮状态  
BT-DB-008	P2	新发现：关联表迁移检查不完整  
BT-DB-001	P1	复核仍存在：迁移前没有自动备份  
BT-DB-002	P2	复核仍存在：备份文件名精度不足  
BT-DB-003	P2	复核仍存在：手动备份失败提示不足  
BT-DB-004	P1	复核仍存在：线程连接未启用外键  
BT-DB-005	P1	复核仍存在：缺少完整数据库损坏恢复流程  
BT-FS-001	P1	复核仍存在：隔离历史记录影响照片删除  
  
注意： BT-DB-001 至 BT-DB-005、BT-FS-001 均是历史编号，本轮没有重复计算为新问题。  
  
⸻  
  
九、测试限制  
  
本轮实际读取：  
  
* app/db.py  
* app/main.py  
* app/core/migration.py  
* app/ui/settings_page.py  
* tools/verify_migration.py  
  
没有执行：  
  
* tools/verify_migration.py  
* 数据库迁移专项脚本；  
* 不同历史版本数据库的真实升级；  
* 模拟迁移中途断电；  
* 多线程外键约束验证；  
* 数据库损坏恢复；  
* 备份文件实际恢复；  
* 文件移动成功但数据库提交失败的异常注入。  
  
tools/verify_migration.py 主要验证迁徙地图数据下载、缓存、解码和 UI，不是 BirdTrace 主数据库迁移验证工具，不能用它证明主数据库迁移安全。  
  
本轮结论属于静态源码审查。  
  
⸻  
  
十、下一轮建议  
  
第 29 轮：数据完整性、数据库查询视图、统计口径、重复记录与长期使用后的数据一致性。  
  
重点检查：  
  
1. records 中同一照片、同一鸟种、不同 rank 的合法性；  
2. 同一照片同一 rank 重复记录的处理；  
3. confirmed_code 与原始 species_code 的一致性；  
4. v_records 是否在所有查询中统一作为生效鸟种来源；  
5. 照片、EXIF、records、tags、collections、spots 之间是否存在孤立记录；  
6. 删除鸟种、更新鸟种目录时是否影响历史识别记录；  
7. 年度统计、鸟种统计、生涯统计是否使用一致的去重口径；  
8. Sidecar 回填后是否可能产生重复或冲突记录；  
9. 数据库长期使用后是否存在无法清理的历史数据。  
  
继续只审查，不修复。所有轮次完成后再统一汇总问题、修复优先级和验证方案。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 29 轮：数据完整性、数据库查询视图、重复记录与统计口径一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / SQLite 数据库工程审查  
本轮结论： 新发现 1 个 P2 问题；复核确认 2 个历史问题仍需保留。  
  
⸻  
  
一、本轮新增问题  
  
BT-DATA-001：查看器手工添加第二种鸟时，数据库仍将新记录写为 rank=1  
  
P2  
  
涉及文件：  
  
* app/ui/viewer.py  
* app/db.py  
* app/ui/life_page.py  
  
源码位置：  
  
* viewer.py：手工添加鸟种入口  
* db.py：add_manual_record  
* db.py：set_main_record  
* db.py：记录去重  
  
源码证据：  
  
查看器的 _add_species()：  
  
def _add_species(self):  
    from .species_pick import SpeciesPickDialog  
    dlg = SpeciesPickDialog(self.lib, t("标注鸟种", "Add species"), self)  
    if dlg.exec() and dlg.selected_code:  
        self.lib.add_manual_record(  
            self.ids[self.index], dlg.selected_code)  
        self._load()  
        self.win.library_changed.emit()  
  
这个入口没有检查当前照片是否已经有鸟种记录。  
  
而 add_manual_record() 的 SQL 固定写入：  
  
"INSERT INTO records(photo_id,species_code,rank,confidence,source,"  
"reviewed,confirmed_code) VALUES(?,?,1,1.0,'manual',1,?)"  
  
这里的 rank 始终为 1。  
  
对照项目已有的 append_record()，它采用：  
  
SELECT IFNULL(MAX(rank),0)+1  
FROM records WHERE photo_id=?  
  
显然，两个方法的多鸟记录追加语义不一致。  
  
复现过程：  
  
1. 一张照片已有一条鸟种记录，rank=1。  
2. 用户在查看器里点击「添加鸟种」。  
3. 选择另一种鸟。  
4. add_manual_record() 再次写入 rank=1。  
5. 一张照片于是出现两条 rank=1 记录。  
  
更重要的是，启动迁移中的 _dedupe_records() 对人工记录采取了特殊保护：  
  
humans = [r for r in rows if score(r) == 3]  
if humans:  
    keep_ids = {r["id"] for r in humans}  
  
因此同一照片、同一 rank 的多条人工记录会全部保留，而不是自动修正成不同 rank。  
  
普通用户影响：  
  
这不是单纯的排序显示问题。  
  
BirdTrace 多处功能依赖 rank=1 表示主鸟，例如：  
  
* 主鸟展示；  
* 主鸟统计；  
* 部分地区统计；  
* 年度和鸟种代表信息；  
* 其他只取 rank=1 的查询。  
  
两条人工记录都成为 rank=1 后，软件可能同时把两种鸟当作主鸟。  
  
这与项目既定的「一张照片可以有多种鸟，但主鸟只有一个」的记录语义不一致。  
  
建议修复方向：  
  
* add_manual_record() 应采用追加 rank，而不是固定 rank=1；  
* 如果当前照片尚无记录，首条自然为 rank=1；  
* 如果已有记录，新记录应追加到最大 rank 之后；  
* 明确重复添加同一有效鸟种时的行为，避免无意义重复；  
* 检查历史数据库中同一照片是否已有多个 rank=1；  
* 历史数据修复应保留人工记录，不能简单删除其中一条。  
  
专项验证建议：  
  
场景	预期  
空白照片手工添加一种鸟	rank=1  
已有一种鸟，再添加第二种	rank=2  
已有两种鸟，再添加第三种	rank=3  
手动切换主鸟	新主鸟 rank=1，其余顺延  
多次重启软件	rank 保持正确  
Sidecar 写出再导入	rank 保持正确  
多条人工记录历史数据迁移	不丢记录，主鸟唯一  
  
⸻  
  
二、查询视图 v_records 复核  
  
1. 生效鸟种统一视图设计合理  
  
v_records 使用：  
  
COALESCE(r.confirmed_code, r.species_code) AS eff_code  
  
因此：  
  
* 原始 AI 识别结果保存在 species_code；  
* 人工确认结果保存在 confirmed_code；  
* 统计和展示使用 eff_code。  
  
这符合人工确认优先、保留 AI 原始结果的设计。  
  
2. 视图连接关系合理  
  
视图以 records 为基础，连接 photos，再左连接 exif。  
  
因此每条有效识别记录能够统一获得：  
  
* 照片路径；  
* 拍摄时间；  
* 年份；  
* 年月；  
* 生效鸟种。  
  
没有发现本轮需要新增登记的视图连接错误。  
  
3. 仍然需要注意 rank=1 的唯一性  
  
records 表没有建立 (photo_id, rank) 唯一约束。  
  
这本身可以理解为兼容历史数据，但当前代码实际上又把 rank=1 当成主鸟标识。  
  
BT-DATA-001 正是这个缺口在实际业务入口中的体现。  
  
建议以后明确维护以下不变量：  
  
* 每张有鸟种记录的照片只有一条 rank=1；  
* 其他鸟种依次为 rank=2、rank=3；  
* 人工改主鸟时重新排列；  
* 删除记录后重新排列；  
* Sidecar 回填和历史迁移不能破坏上述规则。  
  
⸻  
  
三、重复记录清理机制复核  
  
_dedupe_records() 有保护人工记录的优点，但存在边界问题  
  
源码：  
  
db.py：_dedupe_records  
  
当前规则：  
  
* 人工记录优先；  
* 带 top5 候选的记录次之；  
* 其他记录保留最新一条；  
* 多条人工记录全部保留。  
  
这样能够避免历史迁移误删人工标注。  
  
但它的注释又承诺「每条照片每 rank 只留一条」，实际实现并不完全符合这个约束。  
  
本轮通过 BT-DATA-001 已经确认，add_manual_record() 能产生同 rank 的人工记录，因此这个边界并非纯理论情况。  
  
建议： 历史去重不要简单删除多条人工记录，而应先识别记录之间的关系，再安全地重新分配 rank。  
  
⸻  
  
四、统计口径复核  
  
BT-LIFE-001 历史问题复核：仍然存在  
  
原编号继续保留，不重复登记。  
  
源码：  
  
life_page.py：生涯之最  
  
当前 SQL：  
  
SELECT v.eff_code, s.cn, s.en, COUNT(*) c  
FROM v_records v  
JOIN species s ON s.code=v.eff_code  
GROUP BY v.eff_code  
ORDER BY c DESC  
LIMIT 3  
  
这里统计的是识别记录条数，而不是照片数量。  
  
一张照片如果出现同一种鸟的多条有效记录，就可能被重复计数。  
  
与之相比，species_overview() 使用：  
  
COUNT(DISTINCT v.photo_id)  
  
两处统计口径不一致。  
  
影响： 生涯之最「拍摄最多」的数量可能高于真实照片数，甚至影响 TOP3 排名。  
  
这与第 17 轮 BT-LIFE-001 是同一问题。  
  
⸻  
  
五、Sidecar 回填与数据库一致性  
  
本轮重点检查了 app/core/sidecar.py。  
  
1. 人工记录保护  
  
Sidecar 的 _has_human_edit() 会保护：  
  
* confirmed_code 非空；  
* source='manual'；  
* source='rebox'。  
  
本地人工编辑优先的设计正确。  
  
2. Sidecar rank 去重  
  
apply_entry() 会：  
  
* 按 rank 排序；  
* 对重复 rank 去重；  
* 重新按 1、2、3 排列；  
* 验证鸟种代码是否存在于本地 species 表。  
  
这是必要的数据保护。  
  
但要注意：它只处理回填的 Sidecar 数据，不能修复本地已经存在的重复 rank。  
  
3. Sidecar 仍然只是同步镜像  
  
本轮确认 Sidecar 的写出和回填没有改变既定架构：  
  
* SQLite 是工作存储和查询源；  
* Sidecar 用于照片目录迁移、多机互通和恢复；  
* Sidecar 不参与统计查询；  
* 本地已有人工编辑优先。  
  
没有提出改变这套架构的建议。  
  
4. 标签、评分、鸟点和版权回填  
  
Sidecar 对这些字段采用本地已有值优先、空值才补的规则。  
  
没有发现足以新增登记的确定性数据丢失问题。  
  
⸻  
  
六、鸟种统计、年度统计和生涯统计  
  
1. 鸟种照片墙  
  
photos_of_species() 使用：  
  
WHERE v.eff_code=?  
GROUP BY v.photo_id  
  
能够避免同一种鸟在同一张照片出现多条记录时重复显示照片。  
  
这是正确的去重方向。  
  
2. 鸟点鸟种统计  
  
spot_visits() 使用：  
  
COUNT(DISTINCT v.photo_id)  
  
统计每种鸟在鸟点出现的照片数量。  
  
spot_species() 也使用照片去重。  
  
两者的口径一致。  
  
3. 年鸟与生涯首见  
  
lifers() 和 year_summary() 都通过 eff_code 统计。  
  
人工改判会影响生效鸟种和后续统计，不需要改写 AI 原始识别字段。  
  
4. 生涯编号稳定性  
  
第 16 轮 BT-SP-002 已指出：同一首见时间缺少次级排序规则。  
  
本轮仍能看到：  
  
GROUP BY s.code ORDER BY first_at ASC  
  
以及代表照片子查询缺少稳定的次级排序。  
  
该问题继续保留，不重复登记。  
  
⸻  
  
七、本轮通过项  
  
1. SQLite 主表仍然是照片和鸟种记录的工作数据源。  
2. v_records 统一提供人工确认后的 eff_code。  
3. AI 原始 species_code 不会因人工改判而丢失。  
4. 鸟种照片墙按照片 ID 去重。  
5. 鸟点鸟种统计按照片去重。  
6. 年鸟统计按生效鸟种计算。  
7. Sidecar 回填验证鸟种代码有效性。  
8. Sidecar 回填对重复 rank 有去重处理。  
9. 本地人工确认、手工标注和画框记录优先于外部 Sidecar。  
10. 删除单条识别记录后会重新排列剩余 rank。  
11. 主鸟切换通过 set_main_record() 统一重新排列 rank。  
  
⸻  
  
八、本轮问题汇总  
  
编号	严重程度	状态  
BT-DATA-001	P2	新发现：手工添加鸟种固定写入 rank=1  
BT-LIFE-001	P2	历史问题仍存在：生涯之最按记录条数统计  
BT-SP-002	P2	历史问题仍存在：生涯编号同时间缺少稳定次级排序  
  
BT-SP-001 的数据签名问题此前已在第 25 轮复核，本轮不重复登记。  
  
⸻  
  
九、测试限制  
  
实际读取：  
  
* app/db.py  
* app/core/sidecar.py  
* app/ui/viewer.py  
* app/ui/species_page.py  
* app/ui/life_page.py  
  
本轮没有执行：  
  
* 多鸟照片手工添加真实操作；  
* 重复 rank 历史数据库测试；  
* Sidecar 多机往返同步；  
* 迁移前后鸟种统计对比；  
* 年度和生涯统计专项验证；  
* 五万张图库重新跑完整统计验证。  
  
因此本轮结论是源码审查，不代表已经在 Windows 实机复现。  
  
⸻  
  
十、下一轮建议  
  
第 30 轮：照片详情数据、鸟种识别结果展示、主鸟切换、人工编辑与查看器状态一致性专项复核。  
  
重点检查：  
  
1. 照片详情是否始终按 rank 正确展示鸟种；  
2. 多鸟照片是否存在重复主鸟；  
3. 主鸟切换后所有页面是否同步；  
4. 删除、改判、追加鸟种后缓存是否正确失效；  
5. 查看器切换照片时是否残留上一张的记录；  
6. 框选、眼点、候选列表与鸟种代码是否对应；  
7. Sidecar 和 DB 回填后是否造成重复显示；  
8. 识别结果更新后，鸟种详情、时间线、分享卡是否一致。  
  
继续只审查，不修复。全部审查结束后再统一整理修复任务。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 30 轮：照片详情、鸟种识别结果展示、主鸟切换与查看器状态一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / PySide6 / SQLite 代码审查  
本轮结论： 新发现 1 个 P2 问题；未发现足以新增登记的其他确定性缺陷。  
  
⸻  
  
一、本轮新增问题  
  
BT-VIEW-001：人工确认鸟种不在 AI 候选列表中时，查看器下拉框可能显示错误的当前鸟种  
  
P2  
  
涉及文件：  
  
* app/ui/viewer.py  
* app/db.py  
  
源码位置：  
  
* viewer.py：鸟种候选下拉框  
* db.py：set_confirmed  
* db.py：v_records 生效鸟种定义  
  
源码证据：  
  
查看器构造候选列表时，使用 top5_json 中的候选鸟种：  
  
for cand in top5:  
    ...  
    mark = "✓ " if cand["code"] == rec["eff_code"] else ""  
    options.append((..., cand["code"]))  
    if cand["code"] == rec["eff_code"]:  
        current_idx = len(options) - 1  
  
如果候选列表中没有当前生效鸟种，current_idx 就保持初始值 0。  
  
随后：  
  
if not options:  
    options = [(sname(rec["cn"], rec["en"]), rec["species_code"])]  
for label, code in options:  
    combo.addItem(label, code)  
combo.setCurrentIndex(current_idx)  
  
这里有两个问题：  
  
1. top5 非空但不包含当前人工确认鸟种时，下拉框默认显示第一个 AI 候选，而不是数据库中的实际生效鸟种。  
2. top5 为空时，回退使用 rec["species_code"]，而不是 rec["eff_code"]，仍然可能显示原始 AI 鸟种而非人工确认后的鸟种。  
  
而数据库视图明确规定：  
  
COALESCE(r.confirmed_code, r.species_code) AS eff_code  
  
因此，eff_code 才是当前应展示的有效鸟种。  
  
普通用户影响：  
  
例如：  
  
* AI 原始识别为 A 鸟；  
* 用户人工确认改成 B 鸟；  
* B 鸟不在原来的 top5 候选中；  
* 重新打开查看器。  
  
此时照片详情的鸟种名称可能正确显示为 B 鸟，但下方候选下拉框却默认显示 A 鸟或另一个候选。  
  
用户可能误以为人工确认没有保存，或者在不留意的情况下再次选择错误候选。  
  
这属于界面显示状态与数据库真实状态不一致。  
  
建议修复方向：  
  
* 下拉框必须始终包含当前 eff_code；  
* 如果当前生效鸟种不在 top5 中，应额外插入当前鸟种选项；  
* 当前鸟种选项应明确标记为当前生效结果；  
* 空候选列表回退时使用 eff_code，不能使用原始 species_code；  
* 不要因为打开查看器就修改数据库，只有用户主动改变选择时才调用 set_confirmed()。  
  
专项验证建议：  
  
场景	预期  
当前鸟种在 top5 中	正确显示并选中  
人工确认鸟种不在 top5 中	额外显示并选中人工确认鸟种  
top5 为空且已人工确认	显示人工确认鸟种  
原始鸟种与确认鸟种不同	不得把原始鸟种误显示为当前生效鸟种  
关闭并重新打开查看器	当前生效鸟种仍然正确  
用户主动选择另一个候选	只在主动操作后更新确认结果  
  
⸻  
  
二、查看器照片切换与数据重新加载  
  
1. 照片切换时重新读取数据库  
  
PhotoViewer._load() 每次根据：  
  
self.ids[self.index]  
  
调用：  
  
photo, recs = self.lib.photo_detail(self.ids[self.index])  
  
然后重新设置：  
  
* self.photo  
* self.recs  
* 文件信息  
* 鸟种记录  
* 评分  
* 选片状态  
* 标签  
* 版权信息  
  
没有发现鸟种记录直接沿用上一张照片数据的确定性问题。  
  
2. 视频切换时停止上一段播放  
  
切换到非视频照片时调用：  
  
self._video_stop()  
  
停止播放器并清空媒体源。  
  
切换到视频时重新设置当前文件的媒体源。  
  
这条生命周期处理方向正确。  
  
3. 离线照片处理  
  
_load() 会区分：  
  
* 所在磁盘未接入；  
* 原始文件确实不存在。  
  
并提供不同提示。  
  
鸟种记录和照片文字信息仍然可以通过数据库读取，不会因为原图离线就完全丢失详情。  
  
⸻  
  
三、主鸟切换与多鸟记录复核  
  
1. 主鸟切换使用统一数据库入口  
  
viewer.py：  
  
def _set_main(self, record_id: int):  
    self.lib.set_main_record(self.ids[self.index], record_id)  
    _, recs = self.lib.photo_detail(self.ids[self.index])  
    self.recs = recs  
    self._render_records()  
    self.win.library_changed.emit()  
  
db.py 的 set_main_record() 会重新排列记录 rank：  
  
* 用户指定记录设为 rank=1；  
* 其余记录顺延；  
* 提交数据库；  
* 标记对应照片 Sidecar 待同步。  
  
这与项目的主鸟语义一致。  
  
2. 删除单条记录后重新排列  
  
remove_record() 会删除指定记录，并重新排列剩余记录。  
  
全部删除时设置 rec_fail=3，避免启动后自动识别队列再次把照片识别回来。  
  
这条处理符合当前人工确认优先的产品逻辑。  
  
3. 画框识别追加记录  
  
ReboxDialog._accept() 使用：  
  
self.lib.append_record(self.pid, rec)  
  
而不是整组替换的 add_records()。  
  
append_record() 通过：  
  
SELECT IFNULL(MAX(rank),0)+1  
FROM records WHERE photo_id=?  
  
追加记录，避免普通自动识别的整组替换逻辑覆盖已有人工记录。  
  
画框确认后还会主动刷新父查看器记录列表、鸟种库页和待复核页。  
  
这一处理是正确的。  
  
⸻  
  
四、人工改判与跨页面刷新  
  
1. 单条人工改判  
  
set_confirmed() 更新：  
  
* confirmed_code  
* reviewed  
  
保留原始 AI species_code，并触发 Sidecar 同步标记和可选 XMP 写回。  
  
v_records 通过 eff_code 统一提供生效鸟种。  
  
这一设计正确。  
  
2. 查看器主动刷新  
  
_confirm() 和 _set_main() 都会重新调用 photo_detail()，更新当前查看器中的记录，并发出 library_changed 信号。  
  
因此当前照片的记录列表不会只依赖旧的内存数据。  
  
3. 批量人工改判  
  
set_species_batch() 只修改符合条件的记录：  
  
* 更新 confirmed_code；  
* 标记 reviewed=1；  
* 不覆盖原始 AI 结果；  
* 标记对应照片 Sidecar 待同步。  
  
多鸟照片中不符合改判条件的其他记录不会被直接改动。  
  
⸻  
  
五、需要保留的历史问题复核  
  
BT-SP-001：鸟种页面数据签名遗漏人工确认后的生效鸟种  
  
第 16、25 轮已经登记，本轮不重复登记。  
  
species_page.py 的 _data_sig() 仍主要检查：  
  
* records 数量；  
* 最大记录 ID；  
* confidence 汇总；  
* 原始 species_code 数量；  
* 照片评分和选片状态。  
  
人工改判只改变 confirmed_code，可能不改变这些签名字段。  
  
因此鸟种列表仍存在跳过刷新、显示旧统计的风险。  
  
BT-CMP-001：对比模式打星或修改选片状态后没有重新计算推荐排序  
  
第 14 轮已经登记，本轮不重复登记。  
  
compare_dialog.py 的 _rate() 和 _pick() 更新当前帧数据后只调用 _render()，没有重新执行 _recommend()。  
  
因此推荐顺序可能仍然沿用修改前的结果。  
  
BT-CMP-002：对比模式没有完整处理离线或丢失照片  
  
第 14 轮已经登记，本轮不重复登记。  
  
对比模式的图片加载仍没有完整复用普通查看器的离线、缺失和解码失败提示。  
  
⸻  
  
六、本轮通过项  
  
1. 查看器切换照片时重新查询 photo_detail()。  
2. 每张照片的鸟种记录重新加载，不直接复用上一张记录列表。  
3. 主鸟切换通过统一数据库方法重新排列 rank。  
4. 删除单条鸟种记录后重新排列剩余 rank。  
5. 画框识别通过 append_record() 追加，不覆盖既有人工记录。  
6. 画框确认后主动刷新父查看器和相关页面。  
7. 人工改判保留原始 AI 识别结果。  
8. 鸟种详情统一使用 eff_code 作为有效鸟种。  
9. 查看器的评分、选片和标签信息会随当前照片重新读取。  
10. 视频切换时会停止旧媒体源。  
11. 离线照片仍能显示数据库中的详情。  
12. 删除照片前有明确确认提示，且说明不会删除原始照片文件。  
  
⸻  
  
七、本轮问题汇总  
  
编号	严重程度	状态  
BT-VIEW-001	P2	新发现：人工确认鸟种不在 top5 时，下拉框可能显示错误当前选项  
BT-SP-001	P2	历史问题仍需保留  
BT-CMP-001	P2	历史问题仍需保留  
BT-CMP-002	P2	历史问题仍需保留  
  
上一轮 BT-DATA-001 撤回，不纳入正式问题清单。  
  
⸻  
  
八、测试限制  
  
本轮实际读取：  
  
* app/ui/viewer.py  
* app/db.py  
* app/ui/rebox_dialog.py  
* app/ui/species_page.py  
* app/ui/compare_dialog.py  
* app/core/sidecar.py  
  
没有执行：  
  
* Windows 实机查看器交互；  
* 人工确认后关闭并重新打开查看器；  
* top5 不包含人工确认鸟种的专项验证；  
* 多鸟照片连续画框；  
* 多鸟主鸟切换与跨页面刷新；  
* 视频切换与离线文件测试。  
  
因此本轮属于源码静态审查，不代表已经完成运行验证。  
  
⸻  
  
九、下一轮建议  
  
第 31 轮：照片详情之外的全局鸟种展示与操作入口一致性。  
  
重点检查：  
  
1. 时间线卡片、鸟种墙、搜索结果的主鸟展示是否统一；  
2. 多鸟照片在不同页面是否显示一致；  
3. 人工确认鸟种后，分享卡、静态站和导出信息是否统一；  
4. 鸟种名称、英文名、学名是否可能错配；  
5. 鸟种列表更新后旧照片记录是否正确显示；  
6. 页面缓存和后台任务完成信号是否造成短暂或长期旧数据；  
7. 照片详情中的鸟种记录与其他页面的统计口径是否一致。  
  
继续只审查，不修改。全部轮次结束后统一整理问题清单和修复优先级。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 31 轮：全局鸟种展示、搜索结果与跨页面操作一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / SQLite / PySide6 代码审查  
本轮结论： 未发现足以新增登记的确定性缺陷；发现 1 项需要保留的产品语义边界。  
  
⸻  
  
一、时间线鸟种展示与筛选  
  
涉及文件：  
  
* app/db.py  
* app/ui/timeline/__init__.py  
  
源码：  
  
* db.py：timeline()  
* timeline：鸟种筛选  
  
1. 时间线卡片展示主鸟  
  
timeline() 通过 v_records 取得 rank=1 的记录：  
  
LEFT JOIN (  
    SELECT photo_id, eff_code, confidence  
    FROM v_records  
    WHERE rank=1  
    GROUP BY photo_id  
) v0 ON v0.photo_id=p.id  
  
然后连接 species 表取得中英文名称。  
  
优点：  
  
* 主鸟名称来自人工确认后的 eff_code；  
* 不直接使用原始 AI species_code；  
* 未识别照片仍然可以出现在时间线；  
* 不需要为每张照片额外执行鸟种查询。  
  
这与时间线作为照片浏览主入口的定位相符。  
  
2. 鸟种筛选只按主鸟过滤  
  
时间线筛选使用：  
  
p.get("main_code") == self._tl_sp  
  
也就是说，照片中即使有第二种、第三种鸟，只要它们不是主鸟，就不会进入该鸟种胶囊对应的时间线结果。  
  
这不是本轮新发现的 Bug，而是当前实现明确采用的主鸟筛选语义。  
  
⸻  
  
二、鸟种照片墙与时间线的口径差异  
  
涉及文件：  
  
* app/db.py  
* app/ui/species_page.py  
  
源码：  
  
db.py：photos_of_species()  
  
鸟种照片墙使用：  
  
WHERE v.eff_code=?  
GROUP BY v.photo_id  
  
它不限制 rank=1。  
  
因此：  
  
* 主鸟照片会进入对应鸟种墙；  
* 次要鸟记录也会进入对应鸟种墙；  
* 一张照片可以同时出现在多个鸟种的照片墙；  
* 同一种鸟在同一照片有多条记录时，照片墙仍按 photo_id 去重。  
  
这是符合多鸟摄影管理软件实际使用需求的设计。  
  
产品语义待确认：BT-SPECIES-DESIGN-002  
  
当前不同入口的筛选范围：  
  
功能	统计或展示范围  
时间线鸟种胶囊	仅主鸟  
鸟种照片墙	全部有效鸟种  
鸟点鸟种统计	全部有效鸟种  
生涯新种	全部有效鸟种  
省级足迹鸟种数	仅 rank=1  
静态图库站鸟种专题	仅主鸟，沿用此前 BT-SITE-DESIGN-001  
  
这几种口径未必应该全部统一。  
  
例如：  
  
* 时间线按主鸟过滤，适合查看每张照片的主要拍摄对象；  
* 鸟种照片墙包含次要鸟，适合完整浏览所有拍到的鸟；  
* 生涯新种包含次要鸟，才不会漏掉照片中的其他新种。  
  
但省级足迹只按主鸟，而鸟点统计包含全部鸟种，值得在最终产品规则中统一说明。  
  
本轮不将其判定为 Bug。  
  
建议最终确定一份清晰的统计口径说明，避免用户把不同页面的数字误认为互相矛盾。  
  
⸻  
  
三、鸟种库列表和详情  
  
涉及文件：  
  
* app/db.py  
* app/ui/species_page.py  
  
源码：  
  
* db.py：species_overview()  
* species_page.py：_show_list()  
* species_page.py：_species_card()  
  
1. 鸟种名称来自 species 表  
  
列表通过 species_overview() 将有效鸟种代码连接到 species 表，取得：  
  
* 中文名；  
* 英文名；  
* 学名；  
* 科；  
* IUCN 状态；  
* 分类器状态。  
  
卡片展示使用数据库返回的中英文名称。  
  
没有发现本轮足以认定中英文名称错配的代码证据。  
  
2. 鸟种数量按照片去重  
  
species_overview() 使用：  
  
COUNT(DISTINCT v.photo_id) AS n  
  
因此不是简单计算识别记录条数。  
  
这与多鸟照片允许多条记录的设计相适应。  
  
3. 代表照片排序  
  
鸟种卡片代表照片查询采用：  
  
* 标记档位；  
* 美学评分；  
* 拍摄时间。  
  
这与项目统一的照片精选排序方向一致。  
  
4. 搜索条件  
  
species_overview(search) 支持：  
  
* 中文名；  
* 英文名；  
* 学名；  
* 中文拼音；  
* 中文首字母。  
  
UI 搜索词变化会重建列表，并在更换搜索词时重置滚动位置。  
  
没有发现本轮需要新增登记的搜索结果错配问题。  
  
⸻  
  
四、鸟点鸟种统计与生涯统计  
  
涉及文件：  
  
app/db.py  
  
源码：  
  
* spot_visits()  
* spots_overview()  
* spot_species()  
* year_summary()  
  
复核结果：  
  
1. 鸟点鸟种列表按 eff_code 分组。  
2. 鸟点照片数量使用 COUNT(DISTINCT photo_id)。  
3. 鸟点概览鸟种数量使用 COUNT(DISTINCT eff_code)。  
4. 年鸟和生涯新种使用 eff_code。  
5. 生涯编号从当前数据库中的有效记录动态推导。  
6. 省级足迹明确采用 rank=1 的有效鸟种。  
  
没有发现原始 AI 鸟种与人工确认鸟种在这些查询中被混用的新问题。  
  
⸻  
  
五、分享卡鸟种展示  
  
涉及文件：  
  
app/ui/share_dialog.py  
  
源码：  
  
share_dialog.py：_build_info()  
  
当前实现：  
  
photo, recs = self.lib.photo_detail(self.photo_id)  
rec = recs[0] if recs else None  
code = rec["eff_code"] if rec else None  
self.species = self.lib.species_info(code) if code else None  
  
由于 photo_detail() 按 rank 排序，分享卡默认使用主鸟。  
  
并且使用 eff_code，人工确认后的鸟种能够作为分享卡的主要鸟种。  
  
这与分享卡以照片主鸟作为主要标题信息的定位相符。  
  
历史问题 BT-SHARE-001（版权署名优先级）仍需保留，属于版权信息问题，不在本轮重复登记。  
  
⸻  
  
六、静态图库站鸟种展示  
  
涉及文件：  
  
app/core/static_site.py  
  
本轮复核了静态站页面构建、照片数据处理和图片资源引用。  
  
已确认：  
  
* 鸟种专题页使用站点数据中的鸟种代码；  
* 鸟种名称从站点数据取得；  
* 站点页面使用 HTML 转义；  
* 鸟种照片资源通过 Hash 对应；  
* 原图离线或缩略图无法生成时会从站点数据中剔除；  
* 被剔除照片的数量和相关统计会重新计算。  
  
BT-SITE-DESIGN-001 继续保留  
  
静态站当前只按主鸟生成鸟种专题。  
  
而本地鸟种照片墙支持多鸟归属。  
  
这可能是有意控制静态站内容规模，也可能是希望未来让次要鸟也进入专题页。  
  
没有足够依据认定当前实现错误，仍作为产品决策项。  
  
⸻  
  
七、历史问题复核  
  
本轮没有对以下问题作出已修复判断：  
  
编号	问题	当前处理  
BT-SP-001	鸟种页数据签名遗漏人工确认后的生效鸟种	保留  
BT-SP-002	生涯编号同时间缺少稳定次级排序	保留  
BT-LIFE-001	生涯之最统计记录条数而非照片数	保留  
BT-SITE-DESIGN-001	静态站是否展示多鸟种归属	待产品确认  
BT-SHARE-001	分享卡版权署名优先级	保留  
  
⸻  
  
八、本轮通过项  
  
1. 时间线主鸟展示使用 eff_code。  
2. 鸟种照片墙包含全部有效鸟种记录。  
3. 鸟种照片墙按照片 ID 去重。  
4. 鸟种列表数量按照片去重。  
5. 鸟种名称通过代码连接 species 表。  
6. 鸟种搜索支持中文、英文、学名、拼音和首字母。  
7. 鸟点鸟种统计按有效鸟种去重。  
8. 年鸟和生涯统计使用 eff_code。  
9. 分享卡默认使用照片主鸟的生效鸟种。  
10. 静态站照片资源缺失时会执行数据剔除和统计重算。  
11. 未发现本轮足以新增登记的中英文鸟种名称错配问题。  
  
⸻  
  
九、本轮测试限制  
  
本轮实际读取：  
  
* app/db.py  
* app/ui/timeline/__init__.py  
* app/ui/species_page.py  
* app/ui/share_dialog.py  
* app/core/static_site.py  
  
没有执行：  
  
* 多鸟照片跨页面真实浏览；  
* 人工改判后所有页面的 GUI 刷新测试；  
* 鸟种库搜索的中文拼音边界测试；  
* 静态站完整构建和部署；  
* 多鸟种数据库统计对照；  
* 旧鸟种名录更新后的历史记录显示测试。  
  
本轮结论仍属于源码静态审查。  
  
⸻  
  
十、本轮问题汇总  
  
新增确定性 Bug：0。  
  
新增产品语义待确认项：1。  
  
编号	类型	内容  
BT-SPECIES-DESIGN-002	产品设计	时间线、鸟种墙、鸟点、生涯和省级足迹的多鸟种统计范围不同  
  
本轮没有把合理的业务口径差异强行认定为代码缺陷。  
  
⸻  
  
十一、下一轮建议  
  
第 32 轮：鸟种名录、分类数据更新、鸟种代码兼容与历史照片长期可读性。  
  
重点检查：  
  
1. 鸟种数据更新是否可能改变已有代码；  
2. 鸟种更名后旧记录是否仍能正确显示；  
3. 删除或停用鸟种时，历史记录如何处理；  
4. 中英文名、学名、科属目等分类数据是否同步；  
5. 鸟种库版本更新是否会影响人工确认记录；  
6. 识别模型输出的代码是否可能与当前名录不一致；  
7. Sidecar 中的鸟种代码在另一台电脑上能否正确恢复；  
8. 旧鸟种代码失效时是否有可理解的用户提示。  
  
继续只审查、不修复。全部轮次结束后再统一整理完整问题清单。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 32 轮：鸟种名录更新、分类数据、代码兼容与历史照片长期可读性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / SQLite 数据库工程审查  
本轮结论： 新发现 1 个 P1 问题，涉及已有图库升级时的鸟种数据刷新。  
  
⸻  
  
一、本轮新增问题  
  
BT-TAX-001：鸟种名录版本更新后，刷新 species 表可能因外键约束失败，导致已有图库启动失败  
  
P1  
  
涉及文件：  
  
* app/db.py  
* app/main.py  
* app/core/data_pack.py  
  
源码位置：  
  
* db.py：species 表和 records 外键定义  
* db.py：fill_species()  
* main.py：启动时刷新鸟种表  
* data_pack.py：应用待更新数据包  
  
源码证据一：records 对 species 有外键约束  
  
数据库 schema：  
  
CREATE TABLE IF NOT EXISTS species(  
  code TEXT PRIMARY KEY, cn TEXT, en TEXT, sci TEXT,  
  order_cn TEXT, family_cn TEXT, genus TEXT,  
  iucn TEXT, in_classifier INTEGER DEFAULT 0,  
  cn_pinyin TEXT, cn_initials TEXT  
);  
CREATE TABLE IF NOT EXISTS records(  
  id INTEGER PRIMARY KEY AUTOINCREMENT,  
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,  
  species_code TEXT NOT NULL REFERENCES species(code),  
  rank INTEGER, confidence REAL, source TEXT, box_json TEXT, top5_json TEXT,  
  reviewed INTEGER DEFAULT 0, confirmed_code TEXT,  
  eye_json TEXT  
);  
  
也就是说，已有鸟种记录的 species_code 引用了 species.code。  
  
同时，schema 在数据库初始化时启用了：  
  
PRAGMA foreign_keys=ON;  
  
源码证据二：鸟种表刷新采用 INSERT OR REPLACE  
  
fill_species() 构造完整鸟种数据后执行：  
  
self.conn.executemany(  
    "INSERT OR REPLACE INTO species(code,cn,en,sci,order_cn,family_cn,genus,"  
    "iucn,in_classifier,cn_pinyin,cn_initials) "  
    "VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)  
  
这里需要特别注意 SQLite 的语义：  
  
INSERT OR REPLACE 不是普通的字段更新。  
  
发生主键冲突时，SQLite 的 REPLACE 策略会先删除冲突的旧行，再插入新行。  
  
但旧 species 行可能正在被 records.species_code 引用，而这个外键没有设置 ON DELETE CASCADE 或 ON DELETE SET NULL。  
  
因此，在启用外键约束的连接上，替换已经被识别记录引用的 species 行可能触发：  
  
sqlite3.IntegrityError: FOREIGN KEY constraint failed  
  
源码证据三：启动时确实会主动刷新已有鸟种表  
  
main.py：  
  
from .db import SPECIES_DATA_VERSION  
if not lib.species_filled() or \  
        lib.get_setting("species_data_version", "") != SPECIES_DATA_VERSION:  
    lib.fill_species()  
    lib.set_setting("species_data_version", SPECIES_DATA_VERSION)  
  
这意味着：  
  
* 新图库首次填充名录时通常没有旧记录引用；  
* 已有图库升级鸟种数据版本时，会重新执行 fill_species()；  
* 只要旧库中存在引用相关 species 行的识别记录，就可能触发外键错误；  
* species_data_version 的更新发生在 fill_species() 成功之后，因此失败时版本标记不会正常更新。  
  
此外，数据包应用成功后也会把 species_data_version 清空，主动要求下次启动刷新鸟种表。  
  
普通用户影响：  
  
用户正常使用 BirdTrace，图库中已有大量照片和鸟种记录。  
  
之后安装一个更新了鸟种中文名、学名或保护等级的数据版本，重新启动软件。  
  
软件在启动阶段刷新鸟种表时，可能因为旧记录引用了 species 行而失败，导致软件不能正常进入主界面。  
  
这不是某条鸟种显示错误，而是可能影响整个已有图库的启动。  
  
建议修复方向：  
  
1. 对已有 species.code 使用真正的 UPDATE 或 SQLite UPSERT 更新字段，不要通过 REPLACE 删除父表记录。  
2. 新鸟种仍然可以正常插入。  
3. 不要为了绕过问题而关闭外键约束。  
4. 保留已有 records 的 species_code、confirmed_code 和人工编辑。  
5. 对已经不在新名录中的旧代码，制定明确的历史兼容策略，不要直接删除历史数据。  
6. 刷新完成后再更新 species_data_version。  
7. 更新过程应当具备事务保护，避免部分鸟种更新后失败，留下不完整名录。  
  
专项验证建议：  
  
场景	预期  
空数据库首次填充鸟种表	成功  
已有照片和识别记录，刷新相同名录	成功，记录不变  
已有照片和识别记录，更新中文名	成功，历史记录保留  
更新英文名、学名和分类字段	成功，历史记录保留  
更新 IUCN 等级	成功，历史记录保留  
新增鸟种代码	正常插入  
新版本移除旧鸟种代码	旧记录仍可识别和处理  
数据包更新后重新启动	不因名录刷新失败  
更新中途异常	回滚或可安全重试  
更新后人工确认鸟种	confirmed_code 不变  
  
⸻  
  
二、鸟种代码与历史记录兼容性  
  
1. records 保存的是鸟种代码，而不是名称  
  
这是正确的长期数据设计。  
  
历史照片记录不应该依赖某个中文名称永久不变。  
  
例如，鸟种中文名称发生调整时，只要代码保持不变，旧照片仍然可以通过 species.code 找到新的名称。  
  
因此，中文名修订本身不应该被视为历史记录迁移。  
  
2. 鸟种代码变化需要单独处理  
  
当前 records.species_code 直接引用 species.code。  
  
confirmed_code 则是独立字段，没有建立同样的外键约束。  
  
因此，未来如果某个鸟种代码被改名或合并：  
  
* 原始识别代码可能成为旧代码；  
* 人工确认代码也可能成为旧代码；  
* v_records.eff_code 仍可能返回旧代码；  
* 通过 species 表查询名称时可能得不到对应记录。  
  
这类变化不能仅靠刷新中文名称解决。  
  
建议长期保留旧代码映射或兼容别名机制，但不应该在没有真实名录变更案例时直接修改现有记录。  
  
本轮没有发现当前版本已经发生大规模代码重命名的证据，因此不单独登记为 Bug。  
  
⸻  
  
三、旧鸟种从新名录中消失时的处理  
  
fill_species() 使用 INSERT OR REPLACE 更新当前 catalog 中的鸟种，但没有清理不再出现在 catalog 中的旧 species 行。  
  
这意味着旧代码可能继续留在数据库中。  
  
从历史数据兼容角度看，这种行为反而有一定保护作用：  
  
* 历史 records 不会因为名录文件更新就立即失去对应鸟种；  
* 已有照片记录不会被批量删除；  
* 旧鸟种可能仍然可以在数据库中查询。  
  
但也有需要关注的边界：  
  
* 旧鸟种是否应该继续出现在选择器中；  
* 是否应该标记为停用；  
* 是否需要提供旧代码与新代码的对应关系；  
* 旧鸟种是否仍允许用户主动新增记录。  
  
目前没有证据证明旧代码会导致当前数据丢失，因此列为长期兼容性设计事项，不新增缺陷编号。  
  
⸻  
  
四、数据包更新机制复核  
  
涉及：  
  
app/core/data_pack.py  
  
本轮确认数据包更新机制具有以下保护：  
  
1. 数据文件采用白名单。  
2. 下载完成后检查 SHA256。  
3. 同时检查文件大小。  
4. ZIP 路径进行安全检查。  
5. 拒绝符号链接和非法路径。  
6. 替换前保留备份。  
7. 更新失败可以回滚。  
8. 连续失败达到限制后停止自动尝试。  
9. 数据包应用成功后通知启动流程刷新鸟种数据。  
  
这些设计方向正确。  
  
但数据包替换成功并不等于数据库刷新一定成功。  
  
BT-TAX-001 正是数据包安装阶段与 SQLite 名录刷新阶段之间的兼容性问题。  
  
⸻  
  
五、拼音搜索字段刷新复核  
  
_refresh_species_pinyin_if_stale() 使用独立的 PINYIN_VERSION。  
  
词典版本变化后重新计算：  
  
* cn_pinyin  
* cn_initials  
  
并按 species.code 更新。  
  
这里采用的是普通 UPDATE，没有删除 species 行，因此不会触发本轮发现的 REPLACE 外键问题。  
  
中文名覆盖文件更新后，fill_species() 会重新计算拼音字段。  
  
这一部分设计合理。  
  
⸻  
  
六、Sidecar 鸟种代码恢复复核  
  
涉及：  
  
app/core/sidecar.py  
  
当前 Sidecar 保存：  
  
* 原始 code；  
* 人工确认 confirmed；  
* rank；  
* confidence；  
* source；  
* 画框数据；  
* top5 候选；  
* 人工复核状态。  
  
回填时先检查本地 species 表中是否存在对应代码。  
  
如果原始 code 不存在但 confirmed code 有效，会采用有效的 confirmed code。  
  
如果两者都无效，则跳过这条记录。  
  
优点：  
  
* 不会把明显无效的代码直接写入 records；  
* 不会因为 Sidecar 有重复 rank 就无条件生成重复主鸟；  
* 已有本地人工编辑优先；  
* 回填时会重新编号 rank。  
  
但有一个长期兼容性限制：  
  
如果另一台电脑的鸟种名录缺少 Sidecar 中的旧代码，而且没有对应的 confirmed code，当前回填会跳过该记录。  
  
这意味着跨设备恢复依赖两台设备拥有兼容的鸟种代码集合。  
  
这与 Sidecar 作为跨设备数据恢复机制的定位有关，建议未来考虑旧代码别名映射或明确的无法识别记录提示。  
  
目前没有足够证据证明当前随包名录存在实际代码不兼容，因此不新增 Bug。  
  
⸻  
  
七、本轮通过项  
  
1. 鸟种记录保存代码而非名称。  
2. 中文名称覆盖不会直接改变历史鸟种代码。  
3. 鸟种表按版本控制刷新。  
4. 数据包更新成功后会触发鸟种数据刷新。  
5. IUCN 等级与鸟种基础信息分离加载。  
6. 拼音字段使用独立版本号更新。  
7. Sidecar 同时保存原始鸟种和人工确认鸟种代码。  
8. Sidecar 回填检查本地鸟种代码有效性。  
9. 本地人工确认优先于外部 Sidecar。  
10. 未发现当前代码会主动批量删除历史鸟种记录的行为。  
  
⸻  
  
八、本轮问题汇总  
  
编号	严重程度	内容  
BT-TAX-001	P1	鸟种名录版本更新时，INSERT OR REPLACE 可能因 records 外键约束失败  
  
新增确定性风险：1 项。  
  
长期设计待确认：  
  
* 旧鸟种代码是否需要别名映射；  
* 已停用鸟种是否保留在选择器；  
* 不同设备的鸟种名录版本不一致时，Sidecar 如何提示无法恢复的代码。  
  
⸻  
  
九、测试限制  
  
本轮实际读取：  
  
* app/db.py  
* app/main.py  
* app/core/data_pack.py  
* app/core/sidecar.py  
* app/ai/recognize_sub.py  
* app/ui/species_pick.py  
* tools/verify_sidecar.py  
* tools/verify_species_map_fix.py  
  
没有执行：  
  
* 已有 records 的真实名录升级；  
* SQLite 外键冲突复现；  
* 数据包下载和应用；  
* 更新失败回滚；  
* 两台不同名录版本的设备进行 Sidecar 往返恢复；  
* 旧鸟种代码迁移；  
* 真实 Windows 便携版升级测试。  
  
本轮结论是基于 SQLite 外键语义和源码调用路径的静态审查，尚未运行复现脚本。  
  
⸻  
  
十、下一轮建议  
  
第 33 轮：数据包更新、在线检查、下载、备份、安装、回滚与更新后数据库一致性。  
  
重点检查：  
  
1. 更新检查是否正确识别新旧版本；  
2. 下载中断和取消是否清理临时文件；  
3. SHA256 和文件大小校验是否可靠；  
4. ZIP 解压是否有路径穿越风险；  
5. 程序目录替换是否可能影响正在使用的文件；  
6. 备份是否覆盖正确的旧数据；  
7. 更新失败是否能完整回滚；  
8. 更新包连续失败后是否保留可恢复状态；  
9. 更新成功后启动是否能正确完成数据库刷新；  
10. 用户是否能明确知道更新成功、失败或需要重试。  
  
继续只审查、不修改。全部轮次结束后再统一整理完整问题清单和修复优先级。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 33 轮：数据包更新、下载校验、安装替换、备份回滚与更新后数据库一致性  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / Windows 文件系统工程审查  
本轮结论： 新发现 2 个问题：1 个 P1、1 个 P2。  
  
⸻  
  
一、本轮新增问题  
  
BT-PACK-001：多次增量数据包更新后，「恢复内置数据」只能恢复最近一次更新涉及的文件，无法恢复完整内置状态  
  
P1  
  
涉及文件：  
  
* app/core/data_pack.py  
* app/ui/settings_page.py  
* tools/build_datapack.py  
  
源码位置：  
  
* data_pack.py：apply_pending 备份逻辑  
* data_pack.py：restore_builtin  
* settings_page.py：恢复内置数据入口  
* build_datapack.py：增量打包  
  
源码证据一：每次更新只备份本次数据包涉及的文件  
  
apply_pending()：  
  
for f in files:  
    dst = assets_data / f["path"]  
    if dst.exists():  
        shutil.copy2(dst, backup / f["path"])  
        n_bak += 1  
  
这里的 files 是当前数据包清单中的文件，而不是全部白名单文件。  
  
同时，build_datapack.py 的设计就是只打包相对基线发生变化的文件。  
  
因此每次更新产生的备份可能只包含一个或几个文件，并不是完整的数据目录快照。  
  
源码证据二：恢复时只读取最近一个备份目录  
  
src = max(dirs, key=lambda d: d.stat().st_mtime)  
for f in sorted(src.iterdir()):  
    if f.name not in WHITELIST or not f.is_file():  
        continue  
    dst = assets_data / f.name  
    tmp = dst.with_name(dst.name + f".rbak_{ts}")  
    shutil.copy2(f, tmp)  
    os.replace(tmp, dst)  
  
这段逻辑只恢复最近一次备份目录中的文件。  
  
但最近一次备份目录不一定包含所有已经被更新过的文件。  
  
具体复现过程：  
  
假设内置数据有两个文件：  
  
* regions.json  
* cn_name_overrides.json  
  
初始状态：  
  
文件	内置内容  
regions.json	A0  
cn_name_overrides.json	B0  
  
第一次更新只修改 regions.json：  
  
* 备份目录保存 regions.json=A0；  
* 程序目录变为 regions.json=A1；  
* cn_name_overrides.json 仍为 B0。  
  
第二次更新只修改 cn_name_overrides.json：  
  
* 第二个备份目录只保存 cn_name_overrides.json=B0；  
* 程序目录变为 regions.json=A1、cn_name_overrides.json=B1。  
  
现在用户点击「恢复内置数据」。  
  
程序只恢复第二个备份目录：  
  
* cn_name_overrides.json 恢复为 B0；  
* regions.json 仍然是 A1。  
  
最后结果：  
  
文件	恢复后的内容	是否真正回到内置  
regions.json	A1	否  
cn_name_overrides.json	B0	是  
  
但 restore_builtin() 最后会执行：  
  
library.set_setting("data_version_applied", "")  
  
这会把应用状态标记为空，即回到内置基线。  
  
于是软件设置所表达的状态与实际数据文件不一致。  
  
普通用户影响：  
  
用户可能因为数据更新后出现异常，使用「恢复内置数据」功能。  
  
界面显示恢复成功，但实际只是恢复最近一次更新涉及的部分文件。  
  
更麻烦的是，恢复后程序认为自己已经回到内置数据状态，用户可能无法理解为什么仍然存在之前更新的数据。  
  
这直接影响恢复功能的可信度。  
  
建议修复方向：  
  
建议先明确「恢复内置数据」的语义。  
  
如果它确实表示恢复到随程序发布的内置基线，那么应当：  
  
1. 保留一份完整、不可变的内置数据快照，或通过程序包中的内置基线文件恢复；  
2. 不能把最近一次增量备份当作完整内置快照；  
3. 恢复时核对所有白名单文件；  
4. 对原本不存在、后来新增的文件也要正确处理；  
5. 所有文件恢复成功后才能清空 data_version_applied；  
6. 恢复完成后验证文件 Hash 与内置 manifest 一致。  
  
如果产品实际只想恢复到上一次更新之前，则应改成明确的「撤销最近一次更新」，并保证能够完整恢复该次更新前的状态。  
  
这两种功能不能混为一谈。  
  
专项验证建议：  
  
场景	预期  
一次更新只修改一个文件	恢复后所有文件与内置基线一致  
连续两次更新修改不同文件	恢复后两个文件都回到内置基线  
连续三次更新修改不同文件	完整恢复，不残留旧版本数据  
更新新增一个原本不存在的白名单文件	恢复时正确处理该文件  
更新期间失败	不破坏原有完整基线  
恢复后重新启动	实际数据与内置版本标记一致  
恢复后再次检查更新	不出现版本标记与文件内容不匹配  
  
⸻  
  
BT-PACK-002：恢复内置数据不是事务操作，中途失败可能留下部分恢复状态  
  
P2  
  
涉及文件：  
  
* app/core/data_pack.py  
* app/ui/settings_page.py  
  
源码位置：  
  
* data_pack.py：restore_builtin  
* settings_page.py：恢复入口  
  
源码证据：  
  
restore_builtin() 逐个文件执行：  
  
shutil.copy2(f, tmp)  
os.replace(tmp, dst)  
  
但是整个循环没有事务式保护：  
  
* 没有先把全部文件恢复到独立暂存目录；  
* 没有在全部替换前保存当前程序目录的完整快照；  
* 没有统一异常回滚；  
* 没有验证所有文件恢复完成后才更新状态。  
  
如果前几个文件已经替换成功，后一个文件复制或替换时发生异常，函数会直接中断。  
  
此时程序目录可能处于：  
  
* 部分文件是旧版本；  
* 部分文件仍是新版本；  
* data_version_applied 可能仍是原值。  
  
这会产生混合版本数据。  
  
普通用户影响：  
  
例如恢复时磁盘空间不足、文件被其他程序占用、杀毒软件短暂锁定文件。  
  
用户可能遇到恢复失败，但实际已经有部分文件被替换。  
  
再次启动后，软件读取的是混合状态的数据文件。  
  
建议修复方向：  
  
1. 恢复前先验证备份目录中的全部文件。  
2. 将全部待恢复文件复制到临时目录。  
3. 保存当前数据目录快照。  
4. 完成准备后再逐个原子替换。  
5. 任一步失败都回滚已经替换的文件。  
6. 全部成功后才更新 data_version_applied。  
7. 恢复后进行 Hash 校验。  
  
专项验证建议：  
  
* 第一份文件替换成功，第二份替换失败；  
* 临时文件复制过程中磁盘空间不足；  
* 目标文件被占用；  
* 恢复期间程序异常退出；  
* 再次启动时能够识别并恢复到一致状态。  
  
⸻  
  
二、下载与暂存流程复核  
  
涉及文件：  
  
* app/core/data_pack.py  
* app/ui/settings_page.py  
  
1. 下载使用临时文件  
  
下载写入：  
  
part = dest.with_name(dest.name + ".part")  
  
下载成功后：  
  
* 校验 SHA256；  
* 校验文件大小；  
* 使用 part.replace(dest) 原子落盘。  
  
下载中断或取消会删除 .part。  
  
这是正确的下载落盘设计。  
  
2. 进度和取消  
  
_DataPackWorker 在 QThread 中下载。  
  
进度通过 Qt Signal 回到 GUI 线程。  
  
取消时：  
  
* 设置 _cancel=True；  
* 下载循环检查取消状态；  
* 删除 .part；  
* UI 静默关闭取消提示。  
  
没有发现本轮需要新增登记的线程与下载交互缺陷。  
  
3. 暂存文件白名单  
  
stage_pack() 只接受白名单内、同时出现在清单中的文件。  
  
白名单不包含：  
  
* species_catalog.json  
* labels.json  
* 站点模板  
* 任意程序代码文件  
  
这样能够避免数据包更新绕过软件发布流程替换程序代码或识别模型配置。  
  
4. ZIP 路径安全  
  
_entry_unsafe() 检查：  
  
* .. 路径片段；  
* 绝对路径；  
* Windows 盘符；  
* ZIP 符号链接。  
  
发现非法条目时拒绝整个数据包，并清理暂存目录。  
  
这一部分通过源码审查。  
  
⸻  
  
三、安装替换与常规失败回滚复核  
  
涉及：  
  
app/core/data_pack.py  
  
1. 程序目录可写检查  
  
安装前创建临时测试文件。  
  
如果程序目录不可写：  
  
* 不执行替换；  
* 写入 data_update_error；  
* 保留 pending；  
* 等用户将程序移动到可写目录后重试。  
  
符合 Windows 便携版的实际使用场景。  
  
2. 安装前备份  
  
每次安装前会备份本次更新涉及的旧文件。  
  
备份目录放在：  
  
<图库>/data_backup/  
  
程序目录与图库分离的设计得到保留。  
  
3. 单文件替换  
  
采用同目录临时文件和 os.replace()。  
  
这样能够避免直接覆盖过程中出现半截目标文件。  
  
4. 中途失败回滚  
  
安装时逐个重新校验 SHA256。  
  
任何文件校验或替换失败：  
  
* 已替换文件从备份恢复；  
* 原本不存在的文件被删除；  
* pending 保留；  
* 失败计数增加；  
* 连续达到三次失败后归档为 pending.failed-*。  
  
这条常规安装回滚路径有明确设计。  
  
但需要注意：本轮 BT-PACK-002 指的是另一个独立入口 restore_builtin()，不能因为安装回滚已经完善就认为恢复入口也具有同样保护。  
  
⸻  
  
四、启动时应用数据更新复核  
  
涉及：  
  
app/main.py  
  
源码：  
  
main.py：启动早期应用数据包  
  
当前启动顺序：  
  
1. 创建 Library；  
2. 应用待安装数据包；  
3. 如果成功，清空 species_data_version；  
4. 刷新 species 表；  
5. 自动备份数据库；  
6. 创建主窗口；  
7. 显示数据更新成功或失败通知。  
  
这里有两个值得肯定的设计：  
  
* 数据包应用发生异常时，主程序捕获异常，不直接阻止软件启动；  
* 鸟种名录刷新发生在数据包应用之后，能够读取新数据。  
  
但第 32 轮 BT-TAX-001 仍然需要保留：fill_species() 的 INSERT OR REPLACE 可能与已有 records 外键冲突。  
  
这意味着即使数据包本身安装成功，后续数据库刷新仍可能失败。  
  
本轮不重复登记。  
  
⸻  
  
五、自动更新与软件版本更新分离  
  
涉及：  
  
app/core/app_update.py  
  
软件版本更新和数据包更新采用独立机制：  
  
项目	软件版本更新	数据包更新  
更新源	GitHub Releases API	独立数据包清单  
版本识别	语义化软件版本	data_version  
下载对象	Windows 便携 ZIP	数据文件 ZIP  
应用方式	下载软件发布包	启动时替换白名单数据文件  
是否依赖新软件版本	是	不需要  
  
软件版本比较支持：  
  
* 正式版；  
* test；  
* beta；  
* alpha；  
* rc；  
* 前导 v；  
* 多位预发布编号。  
  
例如 test9、test10、test12 能按数字正确排序。  
  
同时，data-latest 这类数据发布标签不会被当成软件版本。  
  
没有发现本轮需要新增登记的软件版本比较问题。  
  
⸻  
  
六、本轮专项验证脚本复核  
  
已读取：  
  
* tools/verify_data_pack.py  
* tools/verify_app_update.py  
  
verify_data_pack.py 已覆盖：  
  
1. 内置清单读取；  
2. 数据包版本比较；  
3. 远端清单下载；  
4. 下载 SHA256；  
5. 下载大小；  
6. 取消下载；  
7. ZIP 白名单；  
8. 路径穿越；  
9. 符号链接；  
10. 文件暂存；  
11. 安装备份；  
12. 安装成功；  
13. 中途失败回滚；  
14. 连续三次失败归档；  
15. 恢复内置；  
16. 更新后的鸟种中文名刷新；  
17. 设置页控件；  
18. 启动冒烟。  
  
覆盖面比较完整。  
  
但有一个明显的测试缺口：  
  
测试只验证了一次更新、一个文件发生变化后恢复的场景。  
  
没有验证：  
  
* 多次增量更新；  
* 不同更新轮次修改不同文件；  
* 最近一次备份只包含部分文件；  
* 恢复后所有白名单文件与内置基线逐一比较。  
  
因此，当前专项验证通过也不能排除 BT-PACK-001。  
  
另外，verify_data_pack.py 的中途失败测试验证了安装回滚，却没有验证 restore_builtin() 自身的中途失败回滚。  
  
本轮没有实际运行这些脚本。  
  
⸻  
  
七、本轮通过项  
  
1. 数据包和软件版本更新分离。  
2. 数据包清单有独立版本号。  
3. 下载使用 .part 临时文件。  
4. 下载完成校验 SHA256 和大小。  
5. 支持下载取消。  
6. ZIP 路径穿越防护。  
7. 白名单限制数据包内容。  
8. 白名单外文件不会进入暂存目录。  
9. 程序目录可写性检查。  
10. 安装前备份本次涉及文件。  
11. 使用同目录临时文件和原子替换。  
12. 安装中途失败有回滚。  
13. 连续失败有上限并归档 pending。  
14. 启动时应用数据包失败不会直接阻止主程序启动。  
15. 更新成功后刷新鸟种名录。  
16. 软件版本预发布比较支持多位编号。  
17. 软件更新和数据包更新使用不同版本体系。  
  
⸻  
  
八、本轮问题汇总  
  
编号	严重程度	问题	状态  
BT-PACK-001	P1	多次增量更新后恢复内置数据不完整	新发现  
BT-PACK-002	P2	恢复内置数据没有整体回滚保护	新发现  
BT-TAX-001	P1	鸟种名录刷新可能触发外键约束失败	第 32 轮已登记  
  
⸻  
  
九、测试限制  
  
本轮实际读取：  
  
* app/core/data_pack.py  
* app/core/app_update.py  
* app/version.py  
* app/main.py  
* app/ui/settings_page.py  
* tools/verify_data_pack.py  
* tools/verify_app_update.py  
* tools/build_datapack.py  
* assets/data/data_manifest.json  
  
没有执行：  
  
* 多轮真实数据包更新；  
* Windows 文件占用场景；  
* 多次增量更新后的恢复；  
* 恢复过程磁盘空间不足；  
* 恢复中途异常退出；  
* 实际 GitHub Releases 下载；  
* Windows 便携版更新后重启。  
  
本轮属于静态源码审查。  
  
⸻  
  
十、下一轮建议  
  
第 34 轮：Windows 便携版发布、ZIP 打包、程序目录结构、资源完整性和首次启动部署。  
  
重点检查：  
  
1. Release ZIP 是否包含运行必需文件；  
2. PySide6、Qt 插件和 WebEngine 资源是否完整；  
3. 识别模型和数据文件是否正确打包；  
4. 用户解压后是否能直接运行；  
5. 程序目录与图库目录是否真正分离；  
6. 更新覆盖旧版本时是否会遗留旧文件；  
7. Windows 路径、权限和中文路径是否安全；  
8. 打包后是否误包含开发机个人数据、密钥或临时文件；  
9. 启动失败时是否有可读错误信息；  
10. Release 发布文件与 GitHub 源码版本是否一致。  
  
继续只审查，不修改。全部审查结束后统一整理问题总表、证据、修复优先级和开发智能体执行方案。  
  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 34 轮：Windows 便携版打包、Release 文件完整性与首次启动部署  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / PyInstaller / Windows 部署工程审查  
本轮结论： 新发现 1 项 P2 用户体验问题，另有 2 项发布验证缺口。  
  
⸻  
  
一、本轮新增问题  
  
BT-PKG-001：缺少模型资产时，GUI 便携版可能直接退出，用户看不到有效错误提示  
  
P2  
  
涉及文件：  
  
* app/main.py  
* packaging/birdtrace.spec  
  
源码位置：  
  
* main.py：模型资产检查  
* birdtrace.spec：EXE 控制台配置  
  
源码证据：  
  
app/main.py 在创建 QApplication 之前检查：  
  
assets = assets_dir()  
if not (assets / "models" / "BirdTraceRecognitionModel.onnx").exists():  
    sys.exit(t(  
        "缺少模型资产: 请将 assets/ 目录放在程序旁, 或运行 tools/extract_assets.py",  
        "Missing model assets: place the assets/ folder next to the app, or run tools/extract_assets.py"  
    ))  
  
但 PyInstaller 配置：  
  
exe = EXE(  
    ...  
    console=False,  
)  
  
这是正常的 Windows GUI 程序配置，但也意味着启动阶段不能依赖控制台输出错误。  
  
sys.exit(message) 会将字符串作为退出信息写入标准错误流。GUI 子系统程序双击启动时通常没有可见控制台，因此用户可能只看到程序窗口一闪而过，甚至完全没有可理解的错误提示。  
  
普通用户影响：  
  
以下情况都可能触发：  
  
* 解压不完整；  
* 杀毒软件误删模型文件；  
* 用户只复制了 EXE，没有复制 assets；  
* 更新或手动整理程序目录时误删模型；  
* 下载的 ZIP 文件损坏或缺少资源。  
  
用户无法直接知道问题是模型缺失，也不知道该如何恢复。  
  
建议修复方向：  
  
1. 在 QApplication 创建前，使用 Windows 原生消息框或其他不依赖完整 Qt 初始化的方式提示错误。  
2. 提示具体缺失文件和预期位置。  
3. 如果存在可恢复的方式，给出明确说明。  
4. 日志记录完整错误信息。  
5. 对关键模型逐一检查，而不只检查一个识别模型文件。  
  
建议至少检查：  
  
* BirdTraceRecognitionModel.onnx  
* 检测模型；  
* cub200_keypoint.onnx；  
* cub200_keypoint.onnx.data；  
* 美学模型。  
  
不必在启动时计算所有大型模型的 SHA256，但至少应当验证文件存在和必要的配套关系。  
  
专项验证建议：  
  
场景	预期  
完整 assets 目录	正常启动  
缺少识别模型	显示明确错误  
缺少检测模型	显示明确错误  
缺少眼点模型权重文件	明确提示缺失配套文件  
assets 整个目录不存在	显示可理解的错误  
中文 Windows 用户路径	错误提示正常显示  
正常运行	不增加明显启动延迟  
  
⸻  
  
二、发布验证缺口  
  
BT-PKG-VERIFY-001：现有包内断言没有覆盖全部运行时资源，不能单独证明便携包完整  
  
涉及文件：  
  
* packaging/make_release.py  
* packaging/birdtrace.spec  
* tools/assert_pkg_100.py  
  
源码位置：  
  
* make_release.py：模型及数据资源复制清单  
* assert_pkg_100.py：文件完整性检查  
  
make_release.py 明确复制了以下模型：  
  
* BirdTraceBirdDetector_YOLO11lSeg.onnx  
* BirdTraceBirdDetector_FP32.onnx  
* BirdTraceRecognitionModel.onnx  
* AestheticTOPIQ_fp16.onnx  
* cub200_keypoint.onnx  
* cub200_keypoint.onnx.data  
  
还复制了：  
  
* 鸟种名录；  
* 地区数据；  
* IUCN 数据；  
* 地理先验数据库；  
* 图鉴数据；  
* 地图资源；  
* 静态站模板；  
* 帮助文档；  
* 许可文件。  
  
这些复制逻辑比较明确。  
  
但 assert_pkg_100.py 文件检查部分只检查了部分关键文件，例如：  
  
* EXE；  
* sp_regions.json；  
* cub200_keypoint.onnx；  
* cub200_keypoint.onnx.data；  
* 检测模型；  
* 识别模型；  
* labels.json；  
* rawpy 目录。  
  
它没有逐项验证所有 COPY_FILES 和全部六个模型是否存在。  
  
例如，AestheticTOPIQ_fp16.onnx、bird_culture.sqlite、地图 JS/CSS、静态站模板、帮助文档和许可文件没有在这一段形成完整的强制清单检查。  
  
风险：  
  
构建脚本中的复制代码虽然存在，但某个文件缺失、路径变化或发布时漏带资源，现有文件断言不一定能发现。  
  
建议修复方向：  
  
从运行时实际依赖出发，建立一份发布资源清单：  
  
* 必需文件；  
* 必需目录；  
* 文件大小下限或 Hash；  
* 配套文件关系；  
* 可选资源。  
  
构建完成后逐项验证。  
  
尤其不要只验证模型文件名，还要检查模型权重文件是否完整。  
  
这项属于发布质量门禁不足，不代表当前公开包已经缺少这些文件。  
  
⸻  
  
BT-PKG-VERIFY-002：缺少明确的冻结版解压后端到端启动验证  
  
涉及文件：  
  
* tools/verify_zip_release.py  
* tools/assert_pkg_100.py  
* .github/workflows/ci.yml  
  
源码位置：  
  
* verify_zip_release.py  
* CI 工作流  
* assert_pkg_100.py  
  
当前验证分成几个部分：  
  
1. assert_pkg_100.py：读取 PyInstaller 归档，检查包内模块符号和部分文件。  
2. verify_zip_release.py：使用虚拟文件测试 ZIP 压缩、目录结构、SHA256 和覆盖保护。  
3. verify_data_pack.py：启动源码态应用进行启动冒烟。  
4. CI：执行 Python 语法、静态检查、国际化和密钥检查。  
  
这些测试各有价值。  
  
但它们并没有形成一个完整的自动化链条：  
  
构建真实 PyInstaller 便携版  
        ↓  
验证全部资源  
        ↓  
生成正式 ZIP  
        ↓  
解压 ZIP 到全新目录  
        ↓  
运行解压后的 EXE  
        ↓  
验证首次启动和核心功能  
        ↓  
退出并再次启动  
  
尤其是源码态启动冒烟不能替代冻结态启动测试。  
  
PyInstaller 环境还有一些源码态不存在的风险：  
  
* Qt 插件加载；  
* DLL 搜索路径；  
* WebEngine 资源加载；  
* DirectML 运行库；  
* 子进程复用主 EXE；  
* 外置模型路径；  
* Windows 中文路径。  
  
建议修复方向：  
  
增加独立的冻结版验收流程：  
  
1. 构建真实 onedir 目录；  
2. 对资源清单进行逐项检查；  
3. 生成便携 ZIP；  
4. 解压到一个新的、包含中文字符的临时目录；  
5. 启动 EXE；  
6. 验证数据库初始化；  
7. 验证模型加载；  
8. 验证识别 worker 子进程；  
9. 验证地图 WebEngine；  
10. 正常退出后再次启动。  
  
如果完整 AI 推理测试耗时较长，可以拆成启动测试和模型推理测试。  
  
⸻  
  
三、打包架构复核  
  
1. PyInstaller 采用 onedir，符合便携版定位  
  
birdtrace.spec：  
  
coll = COLLECT(  
    exe,  
    a.binaries,  
    a.datas,  
    strip=False,  
    upx=False,  
    name="birdtrace",  
)  
  
最终结构是：  
  
birdtrace/  
├── 鸟迹BirdTrace.exe  
├── _internal/  
└── assets/  
  
这比单文件模式更适合包含大型模型和 Qt 运行环境的软件。  
  
2. 模型资产外置  
  
make_release.py 明确复制模型到 EXE 旁边的 assets/models/。  
  
app/paths.py：  
  
def proj_root() -> Path:  
    if getattr(sys, "frozen", False):  
        return Path(sys.executable).resolve().parent  
    return Path(__file__).resolve().parent.parent  
  
打包态始终以 EXE 所在目录作为程序根目录。  
  
因此模型、数据和地图资源可以通过统一的 assets_dir() 定位。  
  
这一设计正确。  
  
3. 识别子进程复用主 EXE  
  
recognize_sub.py 的 build_worker_cmd() 在冻结态直接复用 sys.executable，使用 --recognize-worker 进入识别 worker 模式。  
  
main.py 对该参数有独立分支，不会再次创建 GUI。  
  
同时，worker 将标准输入和输出重新绑定 UTF-8，避免中文路径在 Windows 默认编码下乱码。  
  
这是经过实际问题背景处理过的设计，不建议为了简化打包而改回独立 Python 运行环境。  
  
4. 视频依赖  
  
birdtrace.spec 显式收集：  
  
* PySide6.QtMultimedia  
* PySide6.QtMultimediaWidgets  
  
video.py 通过 Qt Multimedia 进行视频探测和抽帧，没有另行依赖 imageio_ffmpeg 作为正式运行时视频后端。  
  
打包设计与当前代码路径一致。  
  
⸻  
  
四、公开版凭据排除复核  
  
make_release.py --public 设置：  
  
py_env["BT_PUBLIC_BUILD"] = "1"  
  
birdtrace.spec 根据该环境变量排除：  
  
* app.core.credentials_local  
* app.core.credentials_map_local  
  
个人包则显式清除该环境变量，避免外部环境误影响个人包构建。  
  
这套区分是合理的。  
  
同时，assert_pkg_100.py 支持 --public 模式，专门检查公开包的凭据模块和密钥。  
  
需要注意：  
  
make_release.py 目前只是打印：  
  
公开包：不含任何凭据……发布前必须跑 tools/assert_pkg_100.py --public  
  
并没有把该检查作为构建流程的强制步骤。  
  
因此，公开发布仍依赖发布人员正确执行后续检查。  
  
建议将公开包断言纳入正式发布脚本，断言失败时不允许输出最终发布 ZIP。  
  
本轮没有证据证明当前公开 Release 已经泄露凭据，因此不登记为实际泄密事件。  
  
⸻  
  
五、第三方许可与开源发布复核  
  
make_release.py 已经处理：  
  
* 根目录 LICENSE；  
* NOTICE.md；  
* Qt LGPL/GPL 许可文本；  
* requirements 中第三方依赖的许可证；  
* PyInstaller 自身许可证；  
* 依赖许可证的版本目录和相对结构。  
  
还提供 verify_release_licenses.py 专项检查。  
  
这说明发布流程已经考虑到不仅要发布源码，还要为随包分发的二进制依赖提供许可材料。  
  
这一部分设计方向正确。  
  
但本轮只检查了收集逻辑，没有逐一审查所有依赖的实际许可证义务和每份 NOTICE 的准确性，因此不能据此作完整法律合规结论。  
  
⸻  
  
六、便携目录与照片库分离复核  
  
使用说明明确：  
  
* 程序解压到任意可写目录；  
* 默认图库位于 Documents 下的 BirdTraceWin；  
* --library 可以指定图库；  
* 程序目录与照片库目录独立；  
* 程序目录不可写时，数据包更新会提示。  
  
app/paths.py 也以 EXE 目录作为程序根目录。  
  
这符合 Windows 便携版的产品定位。  
  
待实际验证的边界  
  
以下场景本轮没有实机验证：  
  
* 程序放在中文目录；  
* 程序放在带空格的目录；  
* 程序放在移动硬盘；  
* 程序放在只读目录；  
* Documents 重定向到 OneDrive；  
* Windows 用户名包含中文；  
* 从旧版目录直接覆盖升级；  
* 两个版本目录并存时使用同一个图库。  
  
尤其是最后一项，用户文档已经说明一台电脑同一时间使用一个图库，但是否有可靠的多进程数据库保护，还应结合数据库连接与启动流程专项审查。  
  
⸻  
  
七、本轮通过项  
  
1. PyInstaller 使用 onedir。  
2. EXE 旁统一存放外置 assets。  
3. 程序根目录在冻结态正确定位到 EXE 所在目录。  
4. 模型资产使用明确白名单复制。  
5. 眼点模型与外置权重文件成对复制。  
6. rawpy 显式加入 hiddenimports。  
7. pillow-heif 动态库显式收集。  
8. Qt Multimedia 显式加入 hiddenimports。  
9. WebEngine 调试资源和不需要的翻译资源有裁剪策略。  
10. 识别 worker 冻结态复用主 EXE。  
11. worker 标准输入输出强制 UTF-8。  
12. 公开包与个人包凭据模块隔离。  
13. 第三方许可文件自动收集。  
14. 使用说明和更新记录随包分发。  
15. ZIP 支持 ZIP64，适合大型模型文件。  
16. ZIP 使用 .part 暂存并通过 testzip() 校验。  
17. ZIP 输出 SHA256。  
18. 默认拒绝覆盖已有 ZIP。  
  
⸻  
  
八、本轮问题汇总  
  
编号	严重程度	内容	性质  
BT-PKG-001	P2	关键模型缺失时 GUI 程序可能无可见提示地退出	用户体验问题  
BT-PKG-VERIFY-001	P2	包内资源断言没有覆盖全部运行时资源	验收缺口  
BT-PKG-VERIFY-002	P2	缺少解压后冻结版端到端启动验收	验收缺口  
  
本轮没有证据证明当前 v1.0.0-test13 Release ZIP 缺少必要模型或 Qt 依赖。  
  
⸻  
  
九、测试限制  
  
本轮实际读取：  
  
* packaging/birdtrace.spec  
* packaging/make_release.py  
* tools/zip_release.py  
* tools/verify_zip_release.py  
* tools/assert_pkg_100.py  
* tools/verify_release_licenses.py  
* requirements.txt  
* .github/workflows/ci.yml  
* app/paths.py  
* app/main.py  
* app/ai/engine.py  
* app/ai/recognize_sub.py  
* app/core/video.py  
* 便携版使用说明  
  
没有执行：  
  
* PyInstaller 重新构建；  
* Release ZIP 实际解压；  
* Windows 冻结版实机启动；  
* 模型加载和推理；  
* WebEngine 地图测试；  
* DirectML 显卡测试；  
* 旧版本覆盖升级；  
* Windows Defender 隔离场景；  
* 中文路径与移动硬盘实测。  
  
因此，本轮属于打包配置与发布验证流程的静态审查，不代表已经验证了实际发布包在所有 Windows 环境中的运行表现。  
  
⸻  
  
十、下一轮建议  
  
第 35 轮：Windows 文件系统兼容、路径编码、文件权限、长路径、移动硬盘与多进程图库访问。  
  
重点检查：  
  
1. 中文路径和特殊字符路径；  
2. Windows 长路径限制；  
3. 文件占用和共享冲突；  
4. 移动硬盘拔出后的数据库状态；  
5. 只读目录与网络目录；  
6. 同一图库多进程打开；  
7. 程序异常退出时 WAL 文件恢复；  
8. 临时文件清理；  
9. 照片库搬迁和路径重新定位；  
10. Windows 文件系统事件与常用目录扫描之间的一致性。  
  
继续只审查，不修改。全部轮次完成后，再统一形成完整审查报告和修复任务清单。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 35 轮：Windows 文件系统兼容、路径编码、长路径、移动硬盘与多进程图库访问  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / SQLite / Windows 文件系统工程审查  
本轮结论： 新增确定性 Bug 0 项；新增多进程使用边界待确认 1 项。  
  
⸻  
  
一、Windows 路径与照片库目录  
  
1. 照片库路径统一转换为绝对路径  
  
涉及：  
  
* app/db.py：Library.init  
* app/paths.py  
  
当前实现：  
  
self.root = (Path(root) if root else default_library_dir()).resolve()  
self.root.mkdir(parents=True, exist_ok=True)  
(self.root / "thumbnails").mkdir(exist_ok=True)  
self.db_path = self.root / "catalog.db"  
  
优点：  
  
* 使用绝对路径，避免相对路径受到程序工作目录影响；  
* 支持用户通过 --library 指定图库目录；  
* 程序目录和图库目录分离；  
* 缩略图目录随图库保存；  
* 不要求用户把照片放到程序目录下。  
  
这符合 Windows 便携版的定位。  
  
2. 导入路径统一转换为绝对路径  
  
涉及：  
  
app/core/importer.py  
  
scan_sources() 对输入路径执行 resolve()，并对文件夹递归扫描。  
  
导入模式支持：  
  
* ref：引用原位置；  
* copy：复制到图库目标目录；  
* move：移动到图库目标目录。  
  
路径存储使用字符串形式的绝对路径，避免识别子进程在其他工作目录下找不到原图。  
  
这一设计正确。  
  
3. 中文和特殊字符路径  
  
源码中多个关键路径操作使用 pathlib.Path，文件读写采用 Python 文件接口，Sidecar 使用 UTF-8：  
  
p.read_text(encoding="utf-8")  
  
Sidecar 写出也显式指定 UTF-8。  
  
识别 worker 的标准输入输出也设置了 UTF-8。  
  
因此，从源码设计看，没有发现主动使用系统默认编码处理中文照片路径的明显问题。  
  
但仍需注意：  
  
* Windows 文件系统路径和 JSON 内容编码是两个不同层面；  
* Qt、ONNX Runtime、第三方图像库和子进程的路径处理仍需要冻结版实测；  
* 源码使用 UTF-8 不等于所有第三方库都已经通过中文路径测试。  
  
结论：设计通过，冻结版中文路径实测未完成。  
  
⸻  
  
二、移动硬盘离线与文件丢失识别  
  
1. OFFLINE 与 MISSING 分离  
  
涉及：  
  
app/core/offline.py  
  
当前定义：  
  
OK, OFFLINE, MISSING = 0, 1, 2  
  
判定逻辑：  
  
* 所在卷不存在：OFFLINE；  
* 所在卷存在但文件不存在：MISSING；  
* 文件存在：OK。  
  
这一区分非常重要。  
  
例如用户把移动硬盘拔掉：  
  
* 不应该将硬盘上的五万张照片全部判为文件丢失；  
* 不应该要求用户重新链接；  
* 缩略图、识别记录、统计信息仍可使用；  
* 硬盘重新接入后，原路径重新可用。  
  
当前设计符合这些要求。  
  
2. 卷状态按卷缓存  
  
classify_paths() 使用：  
  
online_cache: dict[str, bool] = {}  
  
同一卷只检查一次是否存在。  
  
例如一个移动硬盘中有大量照片，不会为每张照片反复检查卷根是否存在。  
  
离线卷下的照片直接归入该卷的离线集合，不再逐张检查文件。  
  
这有利于大图库离线时的状态扫描效率。  
  
3. UNC 网络路径  
  
drive_root() 在 Windows 下使用 PureWindowsPath。  
  
网络路径：  
  
\\nas\photos\birds\image.jpg  
  
能够识别对应的共享根：  
  
\\nas\photos\  
  
tools/verify_offline.py 也专门验证了 UNC 根路径。  
  
4. 状态缓存和并发扫描  
  
涉及：  
  
app/db.py：file_status 与缓存更新  
  
当前实现包含：  
  
* 缓存有效期；  
* missing 状态回写；  
* 缓存失效；  
* _fs_gen 代际保护；  
* 旧扫描结果失效后不再覆盖新重链接结果。  
  
特别是 _fs_gen：  
  
self._fs_cache = None  
self._fs_gen = getattr(self, "_fs_gen", 0) + 1  
  
能够避免旧扫描快照覆盖新路径状态。  
  
这是值得保留的并发保护。  
  
⸻  
  
三、照片重新链接与换电脑恢复  
  
涉及：  
  
app/db.py：relink_photos  
  
1. 匹配顺序  
  
当前逻辑：  
  
1. 同名候选中优先匹配相同 Hash；  
2. 按文件大小预筛，再比对 Hash，支持改名找回；  
3. 仍未匹配且同名唯一时，允许按名称兼容重链接。  
  
这套顺序符合照片管理软件的实际使用需求。  
  
尤其是改名后仍能通过内容 Hash 找回，优于只依赖文件名。  
  
2. 重链接不会随意覆盖数据库照片  
  
候选文件使用 taken 集合防止同一个目标文件被重复分配给多个照片记录。  
  
重链接后更新：  
  
* photos.path；  
* missing=0；  
* Sidecar 脏目录；  
* 文件状态缓存。  
  
路径变更后重新检查文件状态。  
  
3. 旧问题复核  
  
以下问题属于此前轮次已登记内容，本轮不重复新增：  
  
* BT-FS-003：按同名兼容重链接后 Hash 未更新；  
* BT-FS-004：重链接扩展名白名单不完整；  
* BT-FS-005：增量扫描未覆盖 RAW 和视频。  
  
这些仍应保留在最终问题总表中，不能因为本轮检查通过了普通 JPG 的重链接流程就视为已经解决。  
  
⸻  
  
四、增量扫描与文件系统变化  
  
涉及：  
  
app/core/scan.py  
  
1. 增量扫描不擅自修改图库  
  
扫描输出：  
  
* new；  
* moved；  
* changed；  
* meta_only；  
* unchanged；  
* error。  
  
扫描只产生候选清单，不直接移动、删除或覆盖文件。  
  
这与 BirdTrace 的人工确认优先原则一致。  
  
2. 分层识别文件变化  
  
同路径文件先比较：  
  
* size；  
* mtime。  
  
只有必要时才计算 SHA-256。  
  
相同路径、相同大小、mtime 差异小于一秒的文件直接视为 unchanged。  
  
如果大小或时间变化，再计算内容 Hash：  
  
* Hash 相同：仅元数据变化；  
* Hash 不同：内容变化候选。  
  
这样可以避免每次扫描都重新计算全图库所有文件的 Hash。  
  
3. 扫描根异常处理  
  
根目录不存在时返回错误。  
  
目录枚举异常时返回 error，不会把整个根目录中的照片直接判成文件丢失。  
  
文件状态判定与增量扫描分离，这个边界设计正确。  
  
4. 待关注的扫描边界  
  
当前代码：  
  
it = list(rootp.rglob("*"))  
  
然后对枚举结果进行处理。  
  
本轮没有发现足够证据证明它会错误删除或修改图库记录。  
  
但对以下情况尚缺乏专门测试：  
  
* 某个子目录无访问权限；  
* 扫描过程中目录被移动；  
* 扫描过程中移动硬盘拔出；  
* 网络共享扫描中断；  
* 大量深层嵌套目录；  
* 扫描期间文件正在写入。  
  
建议最终验收时验证：部分子目录不可访问不能导致整个图库状态被误判为文件丢失。  
  
⸻  
  
五、SQLite 多线程和多进程访问  
  
1. 多线程连接隔离  
  
涉及：  
  
app/db.py：Library.conn  
  
当前使用：  
  
self._local = threading.local()  
  
每个线程获取自己的 SQLite 连接。  
  
连接设置：  
  
conn = sqlite3.connect(self.db_path, timeout=30.0)  
conn.row_factory = sqlite3.Row  
conn.execute("PRAGMA busy_timeout=30000")  
  
数据库使用 WAL 模式。  
  
因此，UI、导入、识别等线程不会直接共享同一个 SQLite Connection 对象。  
  
这是正确的线程隔离方式。  
  
但这里再次保留第 2 轮问题：  
  
BT-DB-004：每个线程创建的新 SQLite 连接没有逐连接启用 PRAGMA foreign_keys=ON。  
  
WAL 和 busy timeout 并不能代替外键约束。  
  
本轮不重复登记。  
  
2. 多进程访问：产品边界待确认  
  
待确认  
  
本轮检查：  
  
* app/main.py 启动流程；  
* Library 初始化；  
* SQLite 连接创建；  
* 主窗口创建；  
* 识别 worker 子进程启动。  
  
没有发现明确的应用单实例锁机制，例如：  
  
* QLockFile；  
* Windows 命名互斥体；  
* 其他进程级图库独占锁。  
  
当前 SQLite WAL 可以支持多个进程同时读取，并通过 SQLite 锁机制协调写入。  
  
因此，不能简单地说多个进程同时打开数据库必然损坏数据库。  
  
但需要区分两个场景：  
  
场景 A：同一个图库被两个 BirdTrace 主程序实例打开  
  
可能同时发生：  
  
* 启动数据库迁移；  
* 自动备份；  
* 识别任务；  
* 导入；  
* Sidecar flush；  
* 数据包更新。  
  
虽然 SQLite 能处理数据库级别的锁竞争，但应用层定时任务和文件系统操作是否允许并行，目前没有专门的多实例协调机制证据。  
  
场景 B：同一个图库被两个实例同时修改，且同时写同一照片目录的 Sidecar  
  
Sidecar 使用 UUID 临时文件和 os.replace()，解决了固定临时文件名导致的覆盖问题。  
  
但是两个进程各自维护内存中的 _sc_dirty 集合，Sidecar 写出也没有看到跨进程目录锁。  
  
因此，多个实例同时修改同一图库、同一照片目录时，仍需要验证写出顺序和最终 Sidecar 是否完整。  
  
产品待确认：  
  
BirdTrace 是否明确规定：  
  
同一台电脑同一时间只允许一个 BirdTrace 主程序实例使用同一个图库。  
  
如果是，应在启动时检测并提示，而不是依赖 SQLite 自己协调所有应用层任务。  
  
如果允许多个实例，则需要专门设计跨进程任务协调，至少覆盖数据库迁移、备份、Sidecar 写出和同一照片的并发修改。  
  
目前不将其登记为确定性 Bug，因为产品尚未明确承诺支持多实例同时操作同一图库。  
  
⸻  
  
六、异常退出与 WAL 文件  
  
1. WAL 模式  
  
数据库 schema：  
  
PRAGMA journal_mode=WAL;  
  
WAL 是 SQLite 正常支持的事务日志模式。  
  
程序异常退出时，SQLite 通常能够通过 WAL 恢复已提交事务。  
  
因此，不能把出现以下文件直接判为数据库损坏：  
  
catalog.db-wal  
catalog.db-shm  
  
它们是 WAL 模式下正常使用的辅助文件。  
  
2. 备份机制  
  
Library 使用 SQLite Backup API，而不是简单复制正在使用的 catalog.db 文件。  
  
这比直接复制主数据库文件更可靠。  
  
3. 尚未验证的边界  
  
* 强制终止进程时的 WAL 恢复；  
* 电脑突然断电；  
* 移动硬盘作为图库所在卷时突然拔出；  
* WAL checkpoint 失败；  
* 磁盘空间耗尽；  
* 只读目录下数据库打开失败；  
* 数据库文件和 WAL 文件被安全软件隔离。  
  
这些属于需要 Windows 实机验证的数据库恢复场景。  
  
第 2 轮 BT-DB-005 已经登记数据库完整性检测和用户恢复流程不足，本轮继续保留，不重复新增。  
  
⸻  
  
七、Sidecar 与移动硬盘  
  
涉及：  
  
app/core/sidecar.py  
  
1. 写入失败保留脏标记  
  
flush_sidecars()：  
  
* 先取出脏目录；  
* 逐个尝试导出；  
* 成功则计数；  
* 失败则重新放回脏集合。  
  
因此，移动硬盘离线或目录只读时，不会因为一次写入失败就直接丢弃待同步标记。  
  
2. Sidecar 原子写入  
  
采用 UUID 临时文件：  
  
tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")  
tmp.write_text(text, encoding="utf-8")  
os.replace(tmp, path)  
  
避免多个线程使用固定 .tmp 文件互相覆盖。  
  
Windows 下还专门处理隐藏属性，降低隐藏文件替换时的 PermissionError 风险。  
  
3. 旧问题复核  
  
BT-DB-007：Sidecar dirty 集合只在内存中，强制结束进程或断电可能丢失尚未写出的同步任务。  
  
本轮继续保留。  
  
正常退出时 flush、目录不可达时保留 dirty，都不能完全替代持久化的待同步状态。  
  
这不是本轮新增问题。  
  
⸻  
  
八、本轮通过项  
  
1. 照片库路径统一转换为绝对路径。  
2. 程序目录与照片库目录分离。  
3. 导入路径统一转换为绝对路径。  
4. Sidecar 使用 UTF-8。  
5. 识别 worker 标准输入输出使用 UTF-8。  
6. 移动硬盘离线与文件丢失分开处理。  
7. 离线状态按卷聚合。  
8. UNC 网络共享路径有专门处理。  
9. 文件状态扫描有缓存和代际保护。  
10. 重链接优先使用内容 Hash。  
11. 支持改名后通过 Hash 找回照片。  
12. 重链接目标文件有去重保护。  
13. 增量扫描只生成候选，不直接修改图库。  
14. 增量扫描分层比较 size、mtime 和 Hash。  
15. SQLite 使用 WAL。  
16. SQLite 连接按线程隔离。  
17. SQLite 设置 30 秒 busy timeout。  
18. Sidecar 写入采用唯一临时文件和原子替换。  
19. Sidecar 写入失败保留 dirty 标记。  
20. 数据库备份使用 SQLite Backup API。  
  
⸻  
  
九、本轮问题汇总  
  
编号	严重程度	内容	本轮状态  
无	—	没有新增确定性 Bug	—  
BT-FS-003	P1	同名兼容重链接后 Hash 未更新	历史问题，保留  
BT-FS-004	P2	重链接扩展名覆盖不完整	历史问题，保留  
BT-FS-005	P2	增量扫描未覆盖 RAW 和视频	历史问题，保留  
BT-DB-004	P1	线程连接未逐连接启用外键	历史问题，保留  
BT-DB-005	P1	缺少完整数据库损坏检测和恢复流程	历史问题，保留  
BT-DB-007	P2	Sidecar dirty 状态仅在内存中	历史问题，保留  
  
产品待确认：  
  
* 是否允许同一个图库被多个 BirdTrace 主程序实例同时打开。  
  
⸻  
  
十、测试限制  
  
本轮实际读取：  
  
* app/paths.py  
* app/db.py  
* app/core/offline.py  
* app/core/scan.py  
* app/core/importer.py  
* app/core/exporter.py  
* app/core/sidecar.py  
* app/main.py  
* app/controller.py  
* app/ui/main_window.py  
* tools/verify_offline.py  
* tools/verify_relink.py  
* tools/verify_scan_import.py  
  
已检查专项验证脚本的覆盖范围，但本轮没有执行这些脚本。  
  
没有进行：  
  
* Windows 中文路径实机测试；  
* 超长路径测试；  
* 移动硬盘真实拔插测试；  
* 网络共享断开测试；  
* 两个 BirdTrace 进程同时打开同一图库；  
* 两个进程同时写同一 Sidecar；  
* 强制终止和断电测试；  
* Windows 文件锁和杀毒软件占用模拟；  
* WAL 恢复测试。  
  
因此，本轮不能声称这些 Windows 场景已经全部通过。  
  
⸻  
  
十一、下一轮建议  
  
第 36 轮：照片文件生命周期、缩略图缓存、临时文件、磁盘空间与清理机制。  
  
重点检查：  
  
1. 缩略图缓存是否可能无限增长；  
2. 缓存清理是否会误删仍在使用的文件；  
3. 删除照片后是否留下无用缓存；  
4. 隔离区、恢复和永久清理是否一致；  
5. Sidecar 临时文件失败后是否遗留；  
6. 数据包下载 .part 文件清理；  
7. 导入复制中途磁盘空间不足；  
8. 导出中途失败和残留文件；  
9. 备份文件保留策略；  
10. 用户能否查看图库和缓存实际占用空间。  
  
继续只审查，不修改。全部轮次结束后再统一整理问题清单、证据和修复优先级。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 36 轮：照片文件生命周期、缩略图缓存、临时文件、磁盘空间与清理机制  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + Python / SQLite / Windows 文件系统工程审查  
本轮结论： 新发现 2 项问题：1 项 P1、1 项 P2。  
  
⸻  
  
一、本轮新增问题  
  
BT-EXP-001：原地批量重命名采用两阶段临时文件策略，但第二阶段失败时没有恢复临时文件  
  
P1  
  
涉及文件：  
  
* app/core/exporter.py  
* tools/verify_export.py  
  
源码位置：  
  
* exporter.py：两阶段冲突判断与执行  
* verify_export.py：原地重命名专项验证  
  
源码证据：  
  
execute_plan() 在原地重命名遇到目标冲突时，使用两阶段方案。  
  
第一阶段：  
  
for i, op in enumerate(ops):  
    src = Path(op["src"])  
    if src == Path(op["dst"]):  
        done.append(op)  
        continue  
    tmp = src.with_name(  
        f"{src.stem}.__bt{os.getpid()}_{i}{src.suffix}"  
    )  
    try:  
        os.rename(src, tmp)  
        tmps.append((str(tmp), op["dst"]))  
    except OSError as e:  
        failed.append({"op": op, "error": str(e)})  
  
第二阶段：  
  
for tmp_s, dst_s in tmps:  
    try:  
        os.rename(tmp_s, dst_s)  
        done.append(next(o for o in ops if o["dst"] == dst_s))  
    except OSError as e:  
        failed.append({  
            "op": {"src": tmp_s, "dst": dst_s},  
            "error": str(e)  
        })  
  
问题在于：第二阶段失败时，只记录错误，没有把临时文件恢复到原始路径，也没有将尚未完成的临时文件统一回滚。  
  
而 apply_rename_to_db() 只会更新 done 中的照片记录。  
  
因此可能出现：  
  
* 文件已经从原路径移动到临时名称；  
* 最终目标名称没有生成；  
* 数据库仍然记录原路径；  
* 用户在资源管理器中看不到原文件名；  
* 后续扫描也可能把原照片判为丢失。  
  
具体复现思路：  
  
假设用户批量重命名 100 张照片。  
  
第一阶段将 100 张照片全部改成临时名称。  
  
第二阶段处理到第 60 张时，目标目录发生文件占用、权限变化或其他文件系统错误。  
  
如果该文件的临时名称到目标名称转换失败，当前代码会把错误记录下来，但不会恢复临时文件。  
  
这时该照片仍在磁盘上，却不在数据库原路径和预期目标路径。  
  
如果后续用户没有注意失败清单，可能误以为照片已经丢失。  
  
普通用户影响：  
  
批量原地重命名是高风险操作，因为它直接改变用户原始照片文件名。  
  
用户最需要的是：  
  
* 成功的照片能够正确更新数据库；  
* 失败的照片仍保持原始文件名；  
* 不允许因为一张照片失败而留下无法辨认的临时文件；  
* 能够明确知道哪些照片成功、哪些失败。  
  
目前第二阶段不满足最后三点中的完整恢复要求。  
  
建议修复方向：  
  
两阶段重命名应具备真正的回滚机制：  
  
1. 记录每个文件的原路径、临时路径、目标路径和执行状态。  
2. 第一阶段失败时，恢复已经进入临时名称的文件。  
3. 第二阶段失败时，先恢复当前失败文件。  
4. 对尚未完成的其他临时文件逐个恢复原路径。  
5. 只有最终目标路径确认存在后，才把操作计入 done。  
6. 如果回滚本身失败，保留明确的恢复清单，提示用户临时文件所在位置。  
7. 数据库只更新确认完成的文件。  
  
不能仅依赖 failed 列表，因为文件系统已经发生变化，记录错误不等于恢复文件。  
  
专项验证建议：  
  
场景	预期  
第一阶段第 3 个文件改名失败	前两个文件恢复原名  
第二阶段第 3 个文件改名失败	所有尚未完成的文件恢复原名  
第二阶段目标文件被占用	不留下无法识别的临时文件  
批量重命名中途权限变化	成功与失败项目状态明确  
回滚本身失败	给出临时文件完整路径和恢复清单  
重启软件后重新扫描	不出现因临时名导致的照片丢失  
  
⸻  
  
BT-EXP-002：复制导出直接写最终目标文件，中断或磁盘空间不足时可能留下不完整的导出文件  
  
P2  
  
涉及文件：  
  
* app/core/exporter.py  
* tools/verify_export.py  
  
源码位置：  
  
* exporter.py：execute_plan  
* verify_export.py：复制导出测试  
  
源码证据：  
  
复制模式直接执行：  
  
os.makedirs(Path(op["dst"]).parent, exist_ok=True)  
shutil.copy2(op["src"], op["dst"])  
done.append(op)  
  
没有先复制到临时文件，再原子替换为最终文件名。  
  
如果复制过程中发生异常：  
  
* 磁盘空间不足；  
* 目标磁盘断开；  
* 电脑异常退出；  
* 文件读取中断；  
* 目标目录权限变化；  
  
shutil.copy2() 可能已经创建目标文件并写入部分内容。  
  
异常被捕获后，程序只将操作加入 failed，没有清理可能已经创建的不完整目标文件。  
  
普通用户影响：  
  
例如用户把 500 张照片导出到移动硬盘。  
  
其中一张大文件复制到一半时磁盘空间耗尽。  
  
软件提示该文件导出失败，但目标目录可能仍存在同名的半截文件。  
  
用户再次导出时，计划阶段会发现目标文件已经存在，可能自动使用编号生成另一个文件名。  
  
于是目录里留下：  
  
* 一个不完整的原名文件；  
* 一个后来成功导出的编号文件。  
  
普通用户不容易判断哪个文件完整。  
  
建议修复方向：  
  
复制导出采用临时文件策略：  
  
1. 目标目录中先写入唯一临时文件。  
2. 完整复制并验证文件大小。  
3. 有条件时再验证内容 Hash。  
4. 全部成功后使用 os.replace() 发布最终文件名。  
5. 任何异常都删除临时文件。  
6. 只有最终文件完整存在时才加入 done。  
7. 如果临时文件清理失败，显示明确位置。  
  
对于大批量导出，可以在任务结束后生成成功、失败和残留文件清单。  
  
专项验证建议：  
  
场景	预期  
普通复制	最终文件完整  
复制中途异常	不留下最终名称的半截文件  
目标盘空间不足	明确失败，清理临时文件  
目标盘拔出	不报告成功  
复制后 Hash 不一致	不发布最终文件  
再次执行同一导出	不被上次失败残留文件干扰  
  
⸻  
  
二、缩略图缓存复核  
  
涉及：  
  
* app/media.py  
* app/ui/timeline/__init__.py  
* app/db.py  
  
1. 磁盘缓存结构  
  
当前结构：  
  
<图库>/  
└── thumbnails/  
    ├── 00/  
    ├── 01/  
    ├── ...  
    └── ff/  
  
文件按 Hash 前两位分目录：  
  
<thumbnails>/<hash前2位>/<hash>_<size>.webp  
  
这样避免所有缩略图都放在同一目录。  
  
2. 内存缓存有 LRU 上限  
  
时间线页面：  
  
self._thumb_cache: OrderedDict[int, tuple] = OrderedDict()  
self._thumb_cap = 1500  
  
这是正确的设计。  
  
用户滚动浏览五万张照片时，不会把所有已显示的缩略图永久保留在内存中。  
  
第 13 轮已经审查过这一点，本轮再次确认实现仍存在。  
  
3. 缩略图原子写入  
  
_save_thumb()：  
  
* 先写唯一临时文件；  
* 再 os.replace()；  
* 异常时删除临时文件。  
  
临时文件名包含进程 ID 和线程 ID。  
  
这解决了此前后台线程与界面线程同时生成同一张缩略图时，固定临时文件名互相覆盖的问题。  
  
4. 缩略图磁盘缓存没有全局容量限制  
  
当前磁盘缓存按照片 Hash 和尺寸保存。  
  
时间线可能产生多个尺寸：  
  
* 96；  
* 160；  
* 256；  
* 336；  
* 512。  
  
remove_photo() 会按照片 Hash 删除对应缓存文件。  
  
但是没有看到全图库级别的：  
  
* 磁盘缓存容量上限；  
* 按最近使用时间清理；  
* 根据数据库有效照片 Hash 清理孤立缓存；  
* 缓存目录占用空间统计。  
  
这里暂不登记为确定性 Bug。  
  
原因是缓存本身与有效照片数量相关，且删除照片时已有按 Hash 清理逻辑。没有足够证据证明它会在正常使用中无限增长或导致实际故障。  
  
但随着用户持续导入、移除和重新导入照片，建议增加可选的孤立缓存清理和缓存占用统计。  
  
⸻  
  
三、照片移除与隔离区生命周期复核  
  
1. 从 BirdTrace 移除照片  
  
涉及：  
  
db.py：remove_photo  
  
实现：  
  
* 删除鸟种记录；  
* 删除 EXIF；  
* 删除标签关联；  
* 删除作品集关联；  
* 删除 photos 行；  
* 删除该 Hash 的缩略图缓存；  
* 原始照片文件不动。  
  
这符合产品定位：从图库移除不等于删除用户原始照片。  
  
2. 拒绝片隔离  
  
涉及：  
  
* db.py：quarantine_move  
* db.py：quarantine_restore  
  
隔离区采用可逆移动：  
  
<图库>/隔离区/<操作编号>/  
  
数据库保留原始照片记录、识别、评分和标注，只更新照片路径。  
  
恢复时：  
  
* 检查原路径是否被占用；  
* 原路径被占用就拒绝覆盖；  
* 原目录不存在时重建目录；  
* 恢复原有选片状态；  
* 更新 Sidecar dirty 标记。  
  
这符合用户希望可恢复而不是直接永久删除的操作方式。  
  
3. 历史外键问题继续保留  
  
BT-FS-001：  
  
隔离历史表 quarantine.photo_id 没有 ON DELETE CASCADE，而 remove_photo() 没有清理隔离历史记录。  
  
因此，曾隔离并恢复的照片再执行移除，可能触发外键约束问题。  
  
这是第 4 轮已登记问题，本轮不重复新增。  
  
4. 隔离操作的磁盘与数据库一致性  
  
quarantine_move() 的执行顺序是：  
  
1. 先移动物理文件；  
2. 更新数据库照片路径；  
3. 写入隔离历史；  
4. 最后提交数据库事务。  
  
如果文件已经移动，而后续数据库操作或 commit 失败，磁盘与数据库可能暂时不一致。  
  
这属于值得进一步进行故障注入测试的边界。  
  
但本轮没有足够证据证明常规流程会触发该问题，因此不单独新增缺陷编号。  
  
建议专项测试覆盖移动成功后数据库提交失败、进程异常退出等情况。  
  
⸻  
  
四、自动备份与备份清理复核  
  
涉及：  
  
db.py：maybe_backup  
  
当前备份机制：  
  
* SQLite Backup API；  
* 默认 24 小时一次；  
* 保留最近 7 份；  
* 手动备份可强制执行；  
* 备份失败打印错误并返回 None。  
  
使用 SQLite Backup API 是正确的，避免简单复制主数据库文件造成 WAL 状态不一致。  
  
本轮再次确认：  
  
* BT-DB-002：分钟精度备份文件名可能覆盖同一分钟内的备份；  
* BT-DB-003：手动备份失败没有明确 UI 提示。  
  
均属于第 1 轮历史问题，不重复登记。  
  
备份清理边界  
  
当前按文件名排序保留最近 keep 份。  
  
删除旧备份时捕获 OSError，不会因为某一份旧备份无法删除就阻止新备份返回。  
  
这一点合理。  
  
但没有发现：  
  
* 备份占用空间总量统计；  
* 用户手动删除备份后的完整性检查；  
* 自动检测备份文件能否成功打开；  
* 备份恢复后自动执行 PRAGMA integrity_check。  
  
数据库恢复机制不足继续由 BT-DB-005 覆盖。  
  
⸻  
  
五、临时文件与失败残留复核  
  
本轮检查的临时文件类型：  
  
临时文件	生成位置	当前处理  
缩略图 .tmp	thumbnails	原子替换，异常删除  
数据包 .part	数据更新目录	下载失败或取消时删除  
Sidecar .tmp	照片目录	UUID 临时名，原子替换  
XMP 临时文件	原照片目录	原子替换，异常处理  
导出重命名 .__bt...	原照片目录	第二阶段失败没有完整恢复  
复制导出目标文件	导出目录	直接写最终文件名，失败可能残留  
  
前四种临时文件有明确的保护逻辑。  
  
最后两项分别形成 BT-EXP-001 和 BT-EXP-002。  
  
本轮没有发现一个统一的启动时临时文件清理器。  
  
不建议简单地在启动时删除所有 .tmp 或 .__bt 文件，因为有些文件可能属于仍在运行的另一个进程。  
  
清理必须能判断文件归属和状态。  
  
⸻  
  
六、本轮通过项  
  
1. 时间线内存缩略图缓存采用 LRU。  
2. 内存缓存上限为 1500 张。  
3. 缩略图磁盘按 Hash 分目录。  
4. 缩略图支持多尺寸缓存。  
5. 缺少小尺寸缓存时优先从大尺寸缓存降采样。  
6. 缩略图原子写入。  
7. 缩略图临时文件包含进程和线程标识。  
8. 缩略图生成失败时清理临时文件。  
9. 移除照片时删除对应 Hash 缩略图。  
10. 从 BirdTrace 移除照片不会删除原图。  
11. 隔离区移动文件并保留照片记录。  
12. 隔离恢复时不覆盖原路径已有文件。  
13. 隔离恢复会还原原选片状态。  
14. 数据库备份使用 SQLite Backup API。  
15. 自动备份有保留份数上限。  
16. 数据包下载使用 .part 临时文件。  
17. Sidecar 使用 UUID 临时文件和原子替换。  
  
⸻  
  
七、本轮问题汇总  
  
编号	严重程度	问题	状态  
BT-EXP-001	P1	原地批量重命名第二阶段失败时不恢复临时文件	新发现  
BT-EXP-002	P2	复制导出失败可能留下不完整最终文件	新发现  
BT-FS-001	P1	隔离恢复后移除照片可能触发外键错误	历史问题，保留  
BT-DB-002	P2	备份文件名分钟精度可能覆盖	历史问题，保留  
BT-DB-003	P2	手动备份失败缺少明确提示	历史问题，保留  
BT-DB-005	P1	缺少完整数据库损坏检测和恢复流程	历史问题，保留  
  
⸻  
  
八、测试限制  
  
本轮实际读取：  
  
* app/media.py  
* app/db.py  
* app/core/importer.py  
* app/core/exporter.py  
* app/core/sidecar.py  
* app/controller.py  
* app/ui/quarantine_dialog.py  
* app/ui/timeline/__init__.py  
* tools/verify_viewer.py  
* tools/verify_export.py  
* tools/verify_import_confirm.py  
* tools/verify_scan_import.py  
  
没有执行：  
  
* 导出过程中强制终止；  
* 移动硬盘拔出；  
* 磁盘空间耗尽；  
* Windows 文件占用；  
* 两阶段重命名中途失败注入；  
* 复制导出中途失败注入；  
* 隔离操作数据库提交失败；  
* 五万张图库缓存实际占用统计；  
* 缓存清理压力测试。  
  
因此，本轮属于静态源码审查。  
  
⸻  
  
九、下一轮建议  
  
第 37 轮：用户数据安全、隐私、日志、错误报告、密钥和本地数据暴露边界。  
  
重点检查：  
  
1. 日志是否可能记录照片绝对路径和个人信息；  
2. 错误报告是否包含本地数据库内容；  
3. EXIF GPS 是否可能意外外发；  
4. 云端识别或第三方服务实际发送哪些数据；  
5. 高德和 Cloudflare 凭据保护；  
6. 公开分享站是否泄露本地文件信息；  
7. 临时文件和缓存是否包含敏感元数据；  
8. 数据库、Sidecar、备份是否有隐私说明；  
9. 网络请求是否存在不必要的数据上传；  
10. 用户是否能明确控制公开分享内容。  
  
继续只审查，不修改。全部审查结束后再统一整理完整问题清单、修复优先级和开发智能体执行方案。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 37 轮：用户数据安全、隐私、日志、错误报告、密钥和本地数据暴露边界  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户隐私体验 + Python / Windows / 网络安全工程审查  
本轮结论： 新增确定性问题 1 项 P2；另有历史问题复核和产品边界说明。  
  
⸻  
  
一、本轮新增问题  
  
BT-SEC-001：Cloudflare Token 采用固定 XOR 混淆存储，不能提供实际的凭据保密保护  
  
P2  
  
涉及文件：  
  
* app/core/site_sync.py  
* app/db.py  
* app/ui/settings_page.py  
  
源码位置：  
  
* site_sync.py：混淆和反混淆  
* db.py：设置读写  
* settings_page.py：Token 保存  
  
源码证据：  
  
当前 Cloudflare Token 的保存方式：  
  
_MASK = b"BirdTraceWin-CF-2026"  
def obfuscate(s: str) -> str:  
    data = s.encode("utf-8")  
    out = bytes(a ^ _MASK[i % len(_MASK)]  
                for i, a in enumerate(data))  
    return base64.b64encode(out).decode("ascii")  
  
读取时使用相同固定掩码反向还原。  
  
这不是加密，而是可逆混淆。  
  
任何能够读取程序源码的人，都可以获得固定掩码并还原数据库里的 Token。  
  
另外，设置页的以下凭据仍直接通过普通 set_setting() 保存：  
  
* amap_key  
* map_js_key  
* map_js_secret  
  
因此，复制 catalog.db 的人可能获得用户填写的第三方服务凭据。  
  
普通用户影响：  
  
用户可能把图库数据库当作普通照片管理数据备份，复制给其他电脑、交给技术人员排查，或放进云盘同步。  
  
如果数据库里保存了 Cloudflare Token，接收数据库的人就可能恢复该 Token。  
  
Cloudflare Token 的权限取决于用户创建时授予的权限。如果具有 Pages 编辑权限，泄露后可能被用于修改相应账户下的网站项目。  
  
需要特别说明：  
  
* 高德 JS Key 本身属于客户端使用的 Key，不能按服务器端密码的标准理解；  
* Cloudflare API Token 则是真正需要保护的访问凭据；  
* 固定 XOR 混淆只能防止直接搜索数据库时一眼看到明文，不能防止凭据被提取。  
  
建议修复方向：  
  
1. Windows 版本优先考虑 Windows DPAPI 或 Windows Credential Manager。  
2. 不要把固定字符串 XOR 当作凭据加密。  
3. 数据库只保存凭据引用或必要的非敏感配置。  
4. 复制图库、备份数据库时，不应默认复制可直接使用的 Cloudflare Token。  
5. 提供清除凭据和重新授权入口。  
6. 公开发行版和个人构建版继续严格隔离内置凭据。  
  
这项问题不意味着当前 Cloudflare 上传流程本身存在越权行为，而是本地凭据的静态保护不足。  
  
⸻  
  
二、隐私说明与实际代码行为核对  
  
涉及：  
  
docs/PRIVACY.md  
  
1. 本地 AI 识别  
  
隐私说明承诺：  
  
* 鸟种识别在本机完成；  
* 美学评分在本机完成；  
* 使用随程序分发的 ONNX 模型；  
* 不调用云端 AI 识别 API；  
* 不自动上传照片原件。  
  
本轮检查了启动和识别相关路径，没有发现识别流程将照片原件发送到云端 AI 服务的证据。  
  
结论：符合本地优先定位。  
  
2. 软件没有遥测和崩溃上报  
  
隐私说明明确表示：  
  
* 没有使用统计；  
* 没有遥测；  
* 没有账号体系；  
* 没有自动崩溃上报。  
  
本轮检查启动流程和网络模块，没有发现自动将用户图库信息发送给遥测或崩溃分析服务的实现。  
  
启动时的数据包自动检查默认关闭；用户开启后，只查询远端数据包清单。  
  
软件更新检查也由用户主动触发。  
  
结论：没有发现与隐私说明相矛盾的自动遥测或崩溃上传行为。  
  
3. 地图服务联网  
  
涉及：  
  
amap_view.py  
  
当前地图有两种引擎：  
  
* maplibre_free：使用高德免 Key 栅格瓦片；  
* amap：使用高德官方 JS API，需要用户配置 Key。  
  
地图服务联网属于用户打开地图功能后产生的正常网络请求。  
  
隐私说明也列出了地图瓦片和地名搜索服务。  
  
需要区分：  
  
地图瓦片请求本身不等于上传照片 GPS 或整个照片数据库。  
  
本轮没有发现地图页把整套照片记录发送给高德服务的证据。  
  
⸻  
  
三、高德凭据与本地 HTML 文件  
  
涉及：  
  
amap_view.py：地图 HTML 生成  
  
当前高德 JS 地图页面生成方式：  
  
html = (_HTML.replace("__SECRET__", self._secret)  
        .replace("__KEY__", self._key)  
        ...)  
html_path = self.lib.root / "amap.html"  
html_path.write_text(html, encoding="utf-8")  
  
这意味着：  
  
1. 用户的 JS Key 和安全密钥被写入本地 HTML。  
2. HTML 文件保存在图库根目录。  
3. 地图页面通过 Qt WebEngine 加载。  
4. 更换 Key 后重新生成 HTML。  
  
这符合浏览器端地图引擎的使用方式，但也意味着凭据不只存在数据库设置表中。  
  
用户如果单独复制整个图库目录，也会复制这份 HTML。  
  
这里需要明确一个技术边界：  
  
客户端地图 Key 和客户端安全配置不能被视为绝对不可提取的服务器秘密。  
  
因为它们最终必须交给客户端地图页面使用。  
  
建议：  
  
* 对客户端 Key 设置服务商允许的权限、配额和安全限制；  
* 不要将具有服务器端管理权限的 API Token 放入地图 HTML；  
* 可以考虑将生成的地图 HTML 改为运行期间临时文件，并在安全时机清理；  
* 隐私说明应明确指出图库目录中的 amap.html 可能包含地图客户端凭据。  
  
本轮不另立缺陷编号，因为它与 BT-SEC-001 的本地凭据保护边界相关。  
  
⸻  
  
四、Cloudflare 静态站上传边界  
  
涉及：  
  
* site_sync.py：API 请求  
* site_sync.py：部署流程  
* static_site.py：静态站生成  
  
1. 上传需要用户主动操作  
  
静态站同步使用：  
  
Cloudflare Pages API  
  
部署函数 deploy_folder() 需要调用者明确传入站点目录和凭据。  
  
隐私说明中也明确写明，只有用户点击“同步到云端”才会上传生成的站点。  
  
没有发现程序启动后自动上传站点或照片的流程。  
  
结论：符合主动授权原则。  
  
2. 上传对象是生成的网站，而不是原始图库  
  
静态站生成过程使用缩略图和展示图：  
  
* 256；  
* 640；  
* 1280；  
* 1920。  
  
原始照片不直接作为网站资源发布。  
  
站点数据也经过过滤，不应包含本地绝对路径和精确 GPS。  
  
这与第 10 轮、第 18 轮的审查结论一致。  
  
3. 上传前会计算文件 Hash  
  
site_sync.py 使用文件 Hash 生成部署清单，并向 Cloudflare 查询已有资源。  
  
缺失资源才上传。  
  
这是一种合理的增量发布方式。  
  
4. 旧隐私问题继续保留  
  
BT-PRIV-001：  
  
静态站重新生成时没有清理旧图片，旧照片可能仍留在生成目录并进入部署清单。  
  
这不是本轮新增问题，但它直接影响用户撤下照片后的隐私保护。  
  
必须继续保留，不能因为新生成的 gallery.json 已经过滤照片，就认为旧图片资源也一定消失。  
  
⸻  
  
五、Sidecar 的隐私边界  
  
涉及：  
  
sidecar.py  
  
Sidecar 会保存：  
  
* 鸟种记录；  
* 星级；  
* 美学评分；  
* 选片状态；  
* 标签；  
* 鸟点名称；  
* 鸟点经纬度；  
* 鸟点备注；  
* 照片级版权信息。  
  
这是 BirdTrace 已确定的 DB + Sidecar 架构。  
  
Sidecar 随照片文件夹迁移，是多机互通和换电脑恢复机制的重要组成部分。  
  
这里不是架构缺陷，而是需要明确告知用户的数据边界。  
  
特别是：  
  
用户把整个照片目录压缩后分享给其他人，隐藏的 .birdtrace.json 也可能一起被压缩。  
  
Windows 隐藏属性不等于文件不会被压缩软件收集。  
  
当前隐私说明已经提醒用户注意这一点。  
  
建议继续保留这一提醒，并在未来考虑：  
  
* 导出照片时默认不附带 Sidecar；  
* 分享文件夹前提醒检查隐藏 Sidecar；  
* 提供明确的“包含或排除 BirdTrace 标注文件”选项。  
  
不能因此取消 Sidecar，也不应改变其作为标注镜像和恢复机制的定位。  
  
⸻  
  
六、分享卡隐私  
  
涉及：  
  
* share_dialog.py  
* share_dialog.py：默认地点  
* batch_share_dialog.py  
  
分享卡允许用户控制：  
  
* 拍摄者；  
* 地点；  
* EXIF 拍摄参数；  
* 画面构图；  
* 其他分享卡展示内容。  
  
但默认地点可能组合城市和精确鸟点名称。  
  
这一问题已经在第 10 轮和第 18 轮登记：  
  
BT-PRIV-002：分享卡地点默认包含精确鸟点名称。  
  
本轮确认该设计仍需要保留在最终问题总表。  
  
对于稀有鸟、繁殖地和敏感鸟点，精确地点可能带来不必要的暴露。  
  
建议未来考虑增加：  
  
* 仅显示国家；  
* 仅显示省份；  
* 仅显示城市；  
* 显示完整鸟点；  
* 不显示地点。  
  
默认选项应偏向隐私保护。  
  
⸻  
  
七、日志与错误报告  
  
涉及：  
  
* main.py  
* main.py：启动流程  
* docs/PRIVACY.md  
  
1. 没有发现自动崩溃上报  
  
启动流程中的部分异常采用本地打印或用户提示，没有发现自动发送异常堆栈到外部服务器的行为。  
  
这符合隐私说明。  
  
2. 日志可能包含本地路径  
  
隐私说明提醒：  
  
birdtrace.log 可能包含用户目录路径。  
  
这是合理的隐私提醒。  
  
路径可能暴露：  
  
* Windows 用户目录名称；  
* 照片库目录结构；  
* 移动硬盘卷标；  
* NAS 共享路径；  
* 用户自行设置的文件夹名称。  
  
因此，未来如果增加一键反馈功能，应在发送前提供日志预览和敏感信息检查。  
  
3. 日志实现仍需进一步核实  
  
本轮读取到启动计时文件 startup_timing.log 的条件写入逻辑，但没有在已检查的启动代码中看到完整的 birdtrace.log 初始化配置。  
  
因此不能仅凭隐私说明就认定所有日志内容都已经过统一脱敏。  
  
这属于待进一步确认的实现细节，不作为本轮新增缺陷。  
  
⸻  
  
八、密钥扫描与公开仓库保护  
  
涉及：  
  
tools/check_secrets.py  
  
1. 仓库具有明文密钥扫描  
  
检查范围包括：  
  
* 高德 Key；  
* Cloudflare Token；  
* GitHub Token；  
* 通用 key / secret / token 赋值；  
* Bearer Token；  
* 特定凭据文件是否被 Git 追踪。  
  
脚本只输出文件、行号和模式名称，不输出实际密钥内容。  
  
这是正确的安全设计。  
  
2. CI 已接入扫描  
  
涉及：  
  
.github/workflows/ci.yml  
  
CI 执行：  
  
python tools/check_secrets.py --tracked-only  
  
因此提交代码时，能够自动发现一部分意外进入 Git 追踪清单的凭据。  
  
3. 本机凭据文件隔离  
  
源码通过本机凭据模块提供个人构建默认值：  
  
* credentials_local.py  
* credentials_map_local.py  
  
并通过 .gitignore 隔离。  
  
开源仓库缺少这些文件时，会使用空默认值，用户自行填写。  
  
这是正确的公开构建与个人构建隔离方案。  
  
4. 安全扫描仍有边界  
  
静态正则扫描不能证明：  
  
* 运行时不会打印密钥；  
* 用户自行添加的插件不会上传数据；  
* 个人构建包不含密钥；  
* 已经提交过的历史密钥一定失效。  
  
尤其是过去已经进入公开仓库的密钥，即使后来从当前版本删除，也必须确认已经轮换。  
  
不能把扫描通过等同于全部凭据安全。  
  
⸻  
  
九、本轮通过项  
  
1. 鸟种识别使用本机 ONNX 推理。  
2. 美学评分在本机完成。  
3. 没有发现自动云端 AI 照片上传。  
4. 没有发现自动遥测和崩溃上报。  
5. 软件更新检查由用户主动触发。  
6. 数据包自动检查默认关闭。  
7. 地图服务联网行为在隐私说明中有列明。  
8. 静态站发布需要用户主动操作。  
9. 静态站发布使用生成后的站点资源，不直接上传原始照片。  
10. 静态站不公开精确鸟点坐标和名称。  
11. Sidecar 隐私风险已有明确说明。  
12. 分享卡提供地点和 EXIF 展示控制。  
13. 公开仓库具有密钥扫描脚本。  
14. CI 已运行明文密钥扫描。  
15. 本机凭据文件有 Git 隔离机制。  
16. Cloudflare Token 不以直接明文写入设置表的形式保存。  
  
⸻  
  
十、本轮问题汇总  
  
编号	严重程度	问题	状态  
BT-SEC-001	P2	Cloudflare Token 固定 XOR 混淆，不具备实际保密能力	新发现  
BT-CONFIG-001	P2	第三方凭据本地存储保护不足	历史问题，需结合本轮重新评估  
BT-PRIV-001	P1	静态站重建不清理旧图片	历史问题，保留  
BT-PRIV-002	P2	分享卡地点默认包含精确鸟点名称	历史问题，保留  
BT-MAP-001	P1	地图 Marker 使用 innerHTML 插入不可信鸟点名称	历史问题，保留  
  
⸻  
  
十一、测试限制  
  
本轮实际读取：  
  
* docs/PRIVACY.md  
* app/main.py  
* app/db.py  
* app/core/site_sync.py  
* app/core/static_site.py  
* app/core/sidecar.py  
* app/core/map_creds.py  
* app/ui/amap_view.py  
* app/ui/settings_page.py  
* app/ui/share_dialog.py  
* app/ui/batch_share_dialog.py  
* tools/check_secrets.py  
* .github/workflows/ci.yml  
  
没有执行：  
  
* tools/check_secrets.py；  
* CI；  
* Cloudflare 实际上传；  
* 网络抓包；  
* Windows 凭据存储测试；  
* 数据库凭据提取测试；  
* 地图 Key 权限和配额测试；  
* 静态站部署后的公开资源检查；  
* 分享卡隐私专项脚本。  
  
因此，本轮不声称已经完成网络抓包或实际凭据攻击验证。  
  
⸻  
  
十二、下一轮建议  
  
第 38 轮：第三方依赖、开源许可证、模型与数据资产授权、软件更新供应链安全。  
  
重点检查：  
  
1. Python 依赖及版本固定；  
2. PySide6、Qt WebEngine、ONNX Runtime 等组件许可；  
3. 图像和视频处理库的许可；  
4. 鸟种识别模型的来源和使用授权；  
5. 鸟种名录、IUCN、地区数据的来源和再分发条件；  
6. 随软件发布的地图资源和网页模板；  
7. GitHub Release 下载完整性；  
8. 数据包更新的来源可信度；  
9. 更新清单与 ZIP 内容的绑定；  
10. 第三方许可证是否随最终 Windows 便携包完整分发。  
  
继续只审查，不修改。全部轮次结束后再统一整理问题清单和修复优先级。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 38 轮：第三方依赖、开源许可证、模型与数据资产授权、软件更新供应链安全  
  
审查版本： v1.0.0-test13  
审查方式： GitHub 公开仓库静态源码审查  
审查视角： 普通用户体验 + 开源项目发布合规 + Python / Windows 供应链安全  
本轮结论： 新发现 2 项问题：1 项 P1、1 项 P2；另有 2 项供应链设计风险待确认。  
  
⸻  
  
一、本轮新增问题  
  
BT-LIC-001：默认地图底图和随包省界数据存在尚未解决的第三方授权风险  
  
P1  
  
涉及文件：  
  
* NOTICE.md  
* app/ui/amap_view.py  
* packaging/make_release.py  
  
源码位置：  
  
* NOTICE.md：高德开放平台条款说明  
* NOTICE.md：DataV 省界数据说明  
* amap_view.py：默认地图引擎  
* make_release.py：省界数据进入发布包  
  
源码证据一：默认地图底图  
  
amap_view.py 将：  
  
maplibre_free  
  
设为默认地图引擎。  
  
但这里的 maplibre_free 并不意味着底图数据也是自由授权的。  
  
根据项目自己的 NOTICE：  
  
* 默认使用高德栅格瓦片；  
* 直接访问 webst01–04.is.autonavi.com；  
* 不需要用户提供 Key；  
* NOTICE 明确承认没有找到允许这种使用方式的条款；  
* NOTICE 还指出高德服务条款中的部分条款可能覆盖这种访问方式。  
  
更重要的是，默认配置不是一个隐藏的实验功能，而是新用户打开地图时使用的默认引擎。  
  
源码证据二：省界 GeoJSON  
  
packaging/make_release.py 的 COPY_FILES 中包含：  
  
assets/map/china_provinces.json  
  
因此发布包会携带这份省界数据。  
  
但 NOTICE 对该文件的说明是：  
  
* 来源于阿里 DataV；  
* 数据版权归高德；  
* 官方文档仅说明学习和交流用途；  
* 未找到允许随软件再分发的官方条款。  
  
这意味着当前项目虽然诚实披露了授权状态，但披露本身不能替代授权。  
  
普通用户和项目维护者的影响：  
  
BirdTrace 是面向全球鸟类摄影爱好者的开源项目。  
  
如果项目未来被更多人使用、二次打包或商业化集成，地图服务授权问题可能成为：  
  
* 发布包再分发风险；  
* 地图服务商投诉风险；  
* 项目公开发布和商业合作障碍；  
* 二次开发者无法确认可否继续使用该地图资源。  
  
建议修复方向：  
  
1. 默认地图底图优先使用有明确许可、允许相应使用方式的服务。  
2. 对高德默认免 Key 瓦片取得明确书面授权，或从默认配置中移除。  
3. 对 china_provinces.json 取得可再分发授权，或替换为许可明确的行政区划数据。  
4. 许可不明确的数据不要作为默认公开发行包的必要资产。  
5. 保留地图服务提供方署名和来源信息。  
6. 在地图设置中区分地图引擎与底图数据授权状态，避免用户误以为 MapLibre 本身意味着底图也采用开放许可。  
  
特别说明：  
  
这里不是说 MapLibre GL JS 本身有许可证问题。  
  
MapLibre GL JS 在 NOTICE 中被列为 BSD 3-Clause，且文件头保留许可声明。真正需要解决的是它所加载的底图数据和随包省界资源的授权边界。  
  
这项问题应在继续扩大公开分发前解决。  
  
⸻  
  
BT-LIC-002：第三方许可证收集采用失败后继续构建的策略，可能生成缺少必要许可证文本的发布包  
  
P2  
  
涉及文件：  
  
* packaging/make_release.py  
* tools/verify_release_licenses.py  
* requirements.txt  
  
源码位置：  
  
* make_release.py：collect_dependency_licenses  
* make_release.py：发布包许可证收集  
* verify_release_licenses.py  
* requirements.txt  
  
源码证据：  
  
collect_dependency_licenses() 对依赖许可证文件的处理明确采用容错策略：  
  
if d is None:  
    print(f"licenses: {req} 不在 site_packages(未安装), 跳过")  
    continue  
  
即使找到依赖包，但找不到许可证文件，也只是打印：  
  
未找到许可文件, 继续  
  
不会让构建失败。  
  
专项验证脚本也只强制检查：  
  
* numpy；  
* rawpy；  
* PyInstaller；  
* 依赖目录数量至少 8 个。  
  
对于 onnxruntime-directml，测试仅确认它存在于依赖清单中，并不要求它一定有对应许可证文件。  
  
问题不在于构建脚本需要容错，而在于发布构建缺少严格模式。  
  
开发阶段可以容忍未知包或暂时缺失的许可证文件。  
  
但公开发布包不能在不知情的情况下缺少某个实际随包分发组件的许可证文本。  
  
普通用户影响：  
  
用户下载的是一个完整的便携软件包。  
  
如果某个依赖实际进入 _internal，但其许可证文本没有被收集，用户拿到的包就可能缺少该组件的必要许可声明。  
  
尤其是 Qt、ONNX Runtime、NumPy、rawpy、LibRaw 等组件，不能只依靠一张手工维护的 NOTICE 表格代替实际随包许可证文本。  
  
建议修复方向：  
  
1. 增加发布严格模式。  
2. 对实际进入最终冻结包的第三方组件建立清单。  
3. 每个组件必须有对应许可证文本或明确的合法例外说明。  
4. 缺失许可证时，公开发布构建应失败。  
5. 许可证验证应直接对最终 dist 目录执行，而不仅是检查开发环境的 site-packages。  
6. 将许可证收集结果与最终包内实际组件版本关联。  
7. 允许开发测试模式跳过未知组件，但公开发行模式不允许静默跳过。  
  
⸻  
  
二、依赖版本与可复现构建  
  
1. 当前 requirements.txt 没有完整锁定版本  
  
涉及：  
  
requirements.txt  
  
当前依赖大致如下：  
  
PySide6>=6.6  
onnxruntime-directml>=1.17  
numpy  
pillow  
pillow-heif  
pypinyin  
babel  
rawpy>=0.27  
blake3>=1.0  
  
这意味着：  
  
* 没有统一锁定全部直接依赖版本；  
* 没有看到完整的传递依赖锁定文件；  
* 不同时间执行安装，可能得到不同版本组合。  
  
NOTICE 中列出的版本来自开发环境实测值，并不意味着每次执行 pip install -r requirements.txt 都会得到完全相同的依赖版本。  
  
产品影响：  
  
同一份源码在不同构建机上可能生成不同依赖组合。  
  
这会影响：  
  
* PySide6 和 Qt 运行时兼容性；  
* Pillow、pillow-heif 图像解码；  
* ONNX Runtime DirectML；  
* rawpy 和 LibRaw；  
* 最终许可证清单；  
* 冻结包体积和运行行为。  
  
建议未来使用完整锁定文件，并记录 Python、pip、PyInstaller 和构建环境版本。  
  
本项作为供应链设计风险记录，暂不单独登记为确定性 Bug。  
  
⸻  
  
三、模型和鸟种数据授权核对  
  
1. SuperPicky 识别管线来源  
  
涉及：  
  
* NOTICE.md  
* README.md  
* app/ai/keypoints.py  
* app/core/sharpness.py  
  
NOTICE 声明：  
  
* 识别管线移植自 SuperPicky；  
* 来源项目采用 AGPL-3.0；  
* BirdTrace 使用兼容的 AGPL-3.0；  
* 关键点模型 cub200_keypoint.onnx 来自该项目；  
* 清晰度评分算法也注明移植来源。  
  
这比只写一句“参考了某开源项目”规范得多。  
  
结论：源码许可和来源声明有明确记录。  
  
2. BirdTrace Android 模型  
  
NOTICE 声明：  
  
* 识别主模型；  
* YOLO 检测模型；  
* labels.json；  
* species_catalog.json；  
* geo_prior.sqlite；  
* regions.json；  
* 其他模型相关数据。  
  
均来自 BirdTrace Android 版，并取得作者同意，允许随 Windows 版本公开再分发。  
  
README 也说明：  
  
* 源码仓库不直接包含这些大模型；  
* 可以通过 tools/extract_assets.py 从 APK 提取；  
* 发布包已经包含模型；  
* 没有模型时软件主体仍可运行，只是识别功能不可用。  
  
结论：项目已对模型来源和再分发授权作出明确声明。  
  
本轮没有独立取得授权原件或作者书面许可，因此只能确认项目的声明和代码记录，不能替代对授权文件本身的法律核验。  
  
3. eBird、IUCN、AviList 数据  
  
NOTICE 对以下数据来源分别说明了用途、版本、许可和署名：  
  
* eBird/Clements 鸟种分类；  
* eBird 地区物种清单；  
* eBird Status & Trends 迁徙数据；  
* IUCN 红色名录等级；  
* AviList v2026 对应关系；  
* 《中国观鸟年报》中文名。  
  
值得肯定的是，NOTICE 没有把所有数据都笼统归为“免费开源”。  
  
它区分了：  
  
* 可以随包分发的派生数据；  
* 只能按需下载的数据；  
* 不随包分发的对应表；  
* 许可条件尚未完全核实的数据。  
  
这对开源鸟类软件尤其重要。  
  
4. 中国观鸟年报中文名  
  
NOTICE 已明确说明：  
  
当前版本的正式再分发条款没有核实到官方文本，并披露了相关来源和非商业使用依据。  
  
这是诚实披露，但仍建议未来取得更明确的授权或书面确认。  
  
本轮不新增问题编号，因为已经在 NOTICE 中明确列为未完全核实事项。  
  
⸻  
  
四、Qt、PySide6 和第三方代码许可  
  
1. 项目主许可证  
  
仓库根目录 LICENSE 是：  
  
GNU Affero General Public License Version 3  
  
README 也明确说明项目以 AGPL-3.0 发布。  
  
SuperPicky 的 AGPL-3.0 来源关系在 NOTICE 中有说明。  
  
2. Qt / PySide6  
  
NOTICE 声明：  
  
* PySide6 和 Shiboken6 使用 LGPLv3；  
* 通过动态链接方式使用；  
* 用户可以替换或重新链接包内 Qt 库；  
* 发布包附带 LGPL 和 GPL 许可证全文；  
* 关于对话框说明 Qt for Python；  
* 提供 PySide6 源码获取途径。  
  
packaging/birdtrace.spec 使用 PyInstaller onedir 模式。  
  
Qt 组件以独立动态库形式进入 _internal，这与 NOTICE 所述的动态链接使用方式相符。  
  
不过，静态源码不能单独证明最终发行包在所有 LGPLv3 要求方面均已合规。  
  
特别是用户替换 Qt 库的实际可行性、必要安装信息和最终包内文件，需要对解压后的真实 Windows 发行包进行核验。  
  
这部分应作为最终发布验收项目。  
  
3. rawpy 与 LibRaw  
  
NOTICE 单独列出了：  
  
* rawpy 的 MIT 许可；  
* LibRaw 的 LGPL-2.1 / CDDL-1.0 双许可；  
* LICENSE.LibRaw 随包保留。  
  
这是正确的细化方向，不能只列 rawpy 而忽略其底层组件。  
  
4. MapLibre GL JS  
  
NOTICE 标明 BSD 3-Clause。  
  
同时指出 assets/map/maplibre-gl.js 文件头保留许可声明。  
  
这项通过。  
  
⸻  
  
五、数据包更新供应链安全  
  
涉及：  
  
app/core/data_pack.py  
  
1. 下载校验  
  
当前流程：  
  
1. 下载远端 manifest；  
2. 读取 ZIP 下载地址；  
3. 下载到 .part；  
4. 校验 SHA-256；  
5. 校验文件大小；  
6. 原子落盘；  
7. 解压到 staging；  
8. 检查白名单；  
9. 检查 ZIP 路径；  
10. 校验每个文件 Hash；  
11. 安装前备份；  
12. 替换失败回滚。  
  
这条链路比较完整。  
  
2. ZIP 路径安全  
  
_entry_unsafe() 检查：  
  
* ..；  
* 绝对路径；  
* Windows 盘符；  
* 符号链接。  
  
白名单以外的文件不会进入程序数据目录。  
  
这是值得肯定的防护。  
  
3. 数据包只更新指定数据文件  
  
WHITELIST 包含：  
  
* 地区鸟种清单；  
* 国家和地区名称；  
* 中文名覆盖；  
* IUCN 等级；  
* 鸟类文化数据；  
* 图鉴数据；  
* 地理先验数据。  
  
没有将模型文件和静态站模板加入更新白名单。  
  
这很重要：更新数据包不能任意替换程序代码和识别模型。  
  
4. 下载和安装失败保护  
  
当前具备：  
  
* SHA-256 校验；  
* 文件大小校验；  
* .part 清理；  
* ZIP 非法路径拒绝；  
* 安装前备份；  
* 替换失败回滚；  
* 连续失败归档；  
* 下次启动重试。  
  
这些实现与第 33 轮、第 34 轮的结论一致。  
  
⸻  
  
六、供应链设计风险：远端数据包清单没有数字签名  
  
待确认  
  
涉及：  
  
app/core/data_pack.py：fetch_remote_manifest  
  
当前数据包更新使用：  
  
* HTTPS；  
* GitHub Releases；  
* manifest；  
* ZIP SHA-256；  
* 文件级 SHA-256。  
  
但 manifest 本身没有独立数字签名。  
  
这意味着：  
  
SHA-256 可以证明下载的 ZIP 与 manifest 声称的 Hash 一致，却不能单独证明 manifest 本身确实来自 BirdTrace 官方发布者。  
  
如果远端发布账号、Release 资产或更新镜像被恶意控制，攻击者可以同时替换：  
  
* manifest；  
* ZIP；  
* manifest 中的 Hash。  
  
校验仍可能通过。  
  
不过，这条更新链路只允许安装白名单中的数据文件，不允许任意安装 EXE、DLL 或 Python 代码，因此其风险低于可执行程序自动更新。  
  
建议方向：  
  
* 为远端数据包 manifest 增加离线私钥签名；  
* 客户端内置公钥验证；  
* 镜像只能转发签名数据，不能自行伪造可信更新；  
* 对数据包版本、发布日期和回退版本进行签名绑定。  
  
本项作为供应链设计风险，不直接认定为已发生的安全漏洞。  
  
⸻  
  
七、发布包许可证验证  
  
已有的好设计  
  
tools/verify_release_licenses.py 检查：  
  
* make_release 是否可独立导入；  
* 是否能从真实 site-packages 收集依赖许可证；  
* rawpy 是否带 LibRaw 许可证；  
* NumPy 是否保留 licenses 子目录；  
* 重复收集是否幂等；  
* 未知依赖是否可以容错。  
  
make_release.py 会在打包后：  
  
* 复制根目录 LICENSE；  
* 复制 NOTICE；  
* 复制 Qt 的许可证全文；  
* 收集 Python 依赖许可证；  
* 生成 licenses/README.txt。  
  
这套机制比只在 GitHub 仓库里放一个 LICENSE 文件完整得多。  
  
但由于收集过程允许缺失许可证继续构建，仍然形成 BT-LIC-002。  
  
⸻  
  
八、本轮通过项  
  
1. 根目录 LICENSE 明确采用 AGPL-3.0。  
2. README 对项目许可证有说明。  
3. NOTICE 单独记录 SuperPicky 来源。  
4. NOTICE 对 BirdTrace Android 模型来源有说明。  
5. NOTICE 对 eBird、IUCN、AviList 分别说明数据用途和条款。  
6. 对不确定的授权事项没有伪装成已经获得授权。  
7. PySide6 / Qt 的 LGPL 义务有专门说明。  
8. rawpy 和 LibRaw 的许可分别记录。  
9. MapLibre GL JS 的 BSD 许可有说明。  
10. 发布包根目录会携带 LICENSE.txt 和 NOTICE.md。  
11. 发布包会收集第三方许可证文本。  
12. 有专门的许可证收集验证脚本。  
13. 数据包更新使用 HTTPS。  
14. ZIP 文件校验 SHA-256 和大小。  
15. ZIP 路径穿越和符号链接受到检查。  
16. 数据更新具有白名单。  
17. 数据更新失败有备份和回滚机制。  
18. 数据包不允许任意替换程序代码和模型文件。  
19. 发布包模型和数据来源有独立说明。  
20. README 对公开构建和个人构建作了明确区分。  
  
⸻  
  
九、本轮问题汇总  
  
编号	严重程度	问题	状态  
BT-LIC-001	P1	默认地图底图和省界数据存在授权风险	新发现  
BT-LIC-002	P2	许可证收集缺失时公开构建仍继续	新发现  
BT-PRIV-001	P1	静态站重新生成不清理旧图片	历史问题，保留  
BT-PKG-VERIFY-001	P2	包内资源断言未覆盖全部运行时资源	历史问题，保留  
BT-PKG-VERIFY-002	P2	缺少冻结版解压后端到端启动验收	历史问题，保留  
  
供应链待确认：  
  
* 依赖版本没有完整锁定；  
* 远端数据包 manifest 没有独立数字签名。  
  
⸻  
  
十、测试限制  
  
本轮实际读取：  
  
* LICENSE  
* NOTICE.md  
* README.md  
* requirements.txt  
* app/core/data_pack.py  
* app/ui/amap_view.py  
* packaging/birdtrace.spec  
* packaging/make_release.py  
* tools/verify_release_licenses.py  
* tools/verify_data_pack.py  
* assets/data/data_manifest.json  
  
没有执行：  
  
* 许可证收集验证脚本；  
* 最终发行包许可证清单核验；  
* PyInstaller 实际构建；  
* LGPL 动态库替换测试；  
* 数据包签名验证；  
* 远端 Release 篡改模拟；  
* 高德或 DataV 授权确认；  
* 模型来源授权原件核验。  
  
因此，本轮是源码和发布流程审查，不是法律意见，也不是最终发行包合规认证。  
  
⸻  
  
十一、下一轮建议  
  
第 39 轮：GitHub CI、自动化测试、发布工作流、版本号和 Release 资产一致性。  
  
重点检查：  
  
1. CI 是否覆盖所有关键专项验证脚本；  
2. 测试失败是否真正阻止发布；  
3. Windows 构建环境是否固定；  
4. Release 是否自动生成且校验 SHA-256；  
5. Git Tag、程序版本、Release 名称是否一致；  
6. 公开包与个人包是否可能混淆；  
7. Release ZIP 是否可能包含旧文件；  
8. 自动发布是否可能覆盖错误版本；  
9. CI 是否检查凭据和许可证；  
10. 用户下载到的文件是否能对应到明确的源码提交。  
  
继续只审查，不修改。全部轮次结束后，再统一整理完整问题清单、优先级和修复方案。  
  
  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 39 轮：GitHub Actions、CI 自动化测试与发布工作流  
  
固定审查版本： v1.0.0-test13  
仓库： https://github.com/passant2000/birdtrace-win  
审查视角： 普通用户体验 + 代码质量 + 自动化测试 + 开源发布流程  
本轮结论： 新增 1 项 P2 问题；另有 2 项发布供应链改进事项待确认。  
  
⸻  
  
一、本轮新增问题  
  
BT-CI-001：大量功能验证脚本没有纳入 GitHub CI，代码提交成功不能代表核心功能回归通过  
  
P2  
  
涉及文件：  
  
* .github/workflows/ci.yml  
* tools/verify_*.py  
* tools/assert_pkg_100.py  
  
源码：  
  
CI 工作流  
  
实际检查到的 CI 内容：  
  
当前工作流只有一个 Job：  
  
jobs:  
  static-checks:  
    runs-on: windows-latest  
  
实际执行：  
  
1. Python 3.13 环境初始化；  
2. compileall；  
3. check_undef_names.py；  
4. check_dead_code.py；  
5. check_i18n_static.py；  
6. check_secrets.py --tracked-only。  
  
工作流注释明确说明：  
  
仓库不含模型与大部分数据文件,  
CI 只跑不依赖它们的纯标准库检查;  
tools/verify_*.py 需要配好 assets/ 的开发机,  
不在 CI 跑。  
  
这说明并非开发者忘记了测试，而是目前主动选择了不在 CI 中执行功能验证脚本。  
  
问题在哪里？  
  
仓库里已经有大量专项验证脚本，例如：  
  
* verify_migration.py  
* verify_sidecar.py  
* verify_offline.py  
* verify_export.py  
* verify_burst.py  
* verify_video.py  
* verify_viewer.py  
* verify_data_pack.py  
* verify_app_update.py  
* verify_static_site.py  
* verify_yearbook.py  
* verify_xmp.py  
* verify_concurrent_recog.py  
  
这些脚本覆盖了不少关键业务。  
  
但当前 CI 并不执行它们。  
  
因此可能出现：  
  
* 某个提交通过 CI；  
* 语法检查全部成功；  
* 未定义名字检查成功；  
* 密钥检查成功；  
* 但数据库迁移、照片导入、Sidecar、文件移动、识别生命周期等业务已经出现回归。  
  
CI 仍会显示绿色。  
  
普通用户影响：  
  
用户看到 GitHub 提交或版本对应的 CI 为绿色，容易理解成项目测试通过。  
  
实际上目前的绿色状态只说明几项静态检查通过，不代表主要功能经过自动回归。  
  
这对于一个涉及大量本地照片、数据库和文件操作的软件尤其重要。  
  
建议修复方向：  
  
不要求把全部模型和大型数据资产塞进 GitHub 仓库。  
  
可以将 CI 分为三层：  
  
第一层：纯源码检查  
  
保留现有工作流。  
  
第二层：无大型模型的业务验证  
  
为 CI 准备最小测试资产、临时 SQLite 数据库和虚拟照片文件，执行能够脱离真实模型运行的专项验证。  
  
优先考虑：  
  
* 数据库迁移；  
* Sidecar；  
* 照片导入和移除；  
* 文件重链接；  
* 导出和重命名；  
* 标签与作品集；  
* 选片；  
* 数据包；  
* 软件更新检查；  
* 静态站隐私检查。  
  
第三层：Windows 冻结包验收  
  
在独立 Windows 构建任务中：  
  
* 构建 PyInstaller onedir；  
* 执行包内资源检查；  
* 生成 ZIP；  
* 解压 ZIP；  
* 启动 EXE；  
* 检查核心依赖；  
* 检查关闭和再次启动。  
  
不必每次普通提交都执行完整的大型模型测试，但正式发布前必须有明确的验收关卡。  
  
⸻  
  
二、实际 GitHub CI 运行记录  
  
本轮没有只看 YAML 文件，还读取了 GitHub Actions 实际运行记录。  
  
v1.0.0-test13 对应运行：  
  
https://github.com/passant2000/birdtrace-win/actions/runs/49521700218  
  
检查结果：  
  
项目	实际结果  
Workflow	CI  
Job	static-checks  
Runner	windows-latest  
Python	3.13  
触发方式	push  
运行结果	success  
运行时间	约 21 秒  
静态检查	全部成功  
功能验证脚本	没有执行  
PyInstaller 构建	没有执行  
  
这进一步确认了 BT-CI-001。  
  
注意：这是 GitHub 提供的真实运行记录，不是我在本地重新运行脚本得出的结果。  
  
⸻  
  
三、Git Tag、源码提交与 Release 对应关系  
  
本轮核对通过  
  
检查对象：  
  
* Tag：v1.0.0-test13  
* Release：v1.0.0-test13  
* GitHub Actions 运行：49521700218  
  
读取到：  
  
Tag:  
v1.0.0-test13  
Commit:  
6eaf74ff8981bd42efcb6a36ce9f00ddd742eb74  
  
GitHub Actions 的 head_sha：  
  
6eaf74ff8981bd42efcb6a36ce9f00ddd742eb74  
  
Release 记录：  
  
v1.0.0-test13  
  
因此：  
  
* Tag 指向的提交与 CI 测试提交一致；  
* CI 对应的是此次发布的源码提交；  
* Release 发布时间晚于该次 CI 成功完成时间。  
  
这说明此次发布在源码版本对应关系上是正确的。  
  
没有发现此次 Release 使用了另一个提交的源码 Tag。  
  
⸻  
  
四、Release 资产与 SHA-256  
  
实际读取 GitHub Release API：  
  
公开预发布 v1.0.0-test13  
  
发现：  
  
Asset:  
BirdTrace-1.0.0-test13-portable-win64.zip  
Size:  
759405134 bytes  
GitHub digest:  
sha256:201759e839d701c2097c18f0b797ebb0b700304a918b27f2b4d7c83464ec2205  
  
Release 正文中的 SHA-256 与 GitHub 资产 digest 一致。  
  
同时，tools/zip_release.py 具有：  
  
* ZIP64；  
* .part 临时文件；  
* testzip() 完整性检查；  
* 生成后 SHA-256；  
* 默认禁止覆盖已有目标文件；  
* 输出文件大小和 Hash。  
  
这是合理的发布包制作流程。  
  
本轮没有下载 759 MB 的 ZIP 并重新计算 Hash。  
  
因此只能确认 GitHub API 提供的 digest 与 Release 正文声明一致，不能宣称已独立验证下载文件的实际字节内容。  
  
⸻  
  
五、CI 和发布工作流的其他观察  
  
1. 没有发现自动发布工作流  
  
本轮读取到的 .github/workflows/ 中只有：  
  
ci.yml  
  
目前看到的是：  
  
* GitHub Actions 负责静态检查；  
* Windows 发布包由独立发布脚本构建；  
* ZIP 由独立工具生成；  
* Release 资产通过 GitHub 发布。  
  
这是一种可行的手动发布方式，并不意味着项目必须使用自动发布。  
  
但未来应明确保留发布记录：  
  
* 源码提交；  
* 构建环境；  
* Python 版本；  
* PyInstaller 版本；  
* 依赖锁定信息；  
* 发布 ZIP 的 SHA-256；  
* 最终包验收结果。  
  
这样才能追溯每个公开版本是如何构建出来的。  
  
2. Git Tag 未签名  
  
GitHub API 显示此次提交：  
  
verification:  
verified = false  
reason = unsigned  
  
这不代表源码有问题，也不代表 Release 被篡改。  
  
但对于长期维护的公开项目，签名 Tag 或构建证明可以进一步提高发布者身份和来源可验证性。  
  
暂列为供应链强化建议，不登记为确定性 Bug。  
  
3. GitHub Actions 使用版本标签引用 Action  
  
当前工作流使用：  
  
uses: actions/checkout@v4  
uses: actions/setup-python@v5  
  
这是常见写法。  
  
不过，版本标签并非固定的不可变提交引用。若希望进一步提高供应链安全性，可以改用经过核验的完整 commit SHA，并通过 Dependabot 等方式维护升级。  
  
本轮不把它单独认定为漏洞。  
  
⸻  
  
六、本轮通过项  
  
1. CI 使用 Windows Runner，与目标平台一致。  
2. Python 版本明确指定为 3.13。  
3. 有语法编译检查。  
4. 有未定义名称检查。  
5. 有死代码检查。  
6. 有静态国际化检查。  
7. 有密钥扫描。  
8. CI 失败会使对应 Job 失败。  
9. CI 触发 push 和 pull_request。  
10. 本次 Release 的 Tag 与 CI 提交一致。  
11. 本次 Release 发布晚于对应 CI 成功时间。  
12. Release 提供便携 ZIP。  
13. GitHub API 提供资产 SHA-256 digest。  
14. ZIP 工具有临时文件和 ZIP 完整性检查。  
15. ZIP 工具默认禁止覆盖已有目标。  
16. 发布包构建与 ZIP 生成分离，流程容易追溯。  
  
⸻  
  
七、本轮问题汇总  
  
编号	严重程度	问题	状态  
BT-CI-001	P2	核心功能验证脚本没有纳入 GitHub CI	新发现  
  
供应链待确认：  
  
* Git Tag 尚未签名；  
* GitHub Actions 使用版本标签而非固定 commit SHA；  
* 发布包目前没有完整的自动化构建与验收流水线。  
  
⸻  
  
八、测试限制  
  
本轮实际读取：  
  
* .github/workflows/ci.yml  
* packaging/make_release.py  
* tools/zip_release.py  
* tools/assert_pkg_100.py  
* tools/verify_zip_release.py  
* tools/verify_app_update.py  
* packaging/birdtrace.spec  
* GitHub Tag API；  
* GitHub Release API；  
* GitHub Actions workflow 和 run；  
* GitHub Actions job 及步骤记录。  
  
没有执行：  
  
* 本地 Python 测试；  
* 全部专项验证脚本；  
* PyInstaller 构建；  
* ZIP 实际下载和重新计算 Hash；  
* Windows 冻结版实机启动；  
* 签名 Tag 验证；  
* 完整自动发布流程。  
  
⸻  
  
九、下一轮建议  
  
第 40 轮：软件更新、版本管理、Release 版本选择和用户升级路径。  
  
重点核对：  
  
1. 正式版和预发布版本选择；  
2. 版本号比较；  
3. 用户是否可能被错误地引导升级；  
4. ZIP 下载和完整性验证；  
5. 更新失败和覆盖升级；  
6. 旧版本数据兼容；  
7. 软件更新与数据包更新是否互相干扰；  
8. Release 资产选择和下载地址；  
9. 版本回退风险；  
10. 更新提示是否会误导普通用户。  
  
本轮只审查，不修改。最终交付目标仍然是完整问题总表和统一修复任务书。  
BirdTrace v1.0.0-test13 源码审查报告  
  
第 40 轮：软件更新、版本管理、Release 选择与用户升级路径  
  
固定审查版本： v1.0.0-test13  
审查视角： 普通用户升级体验 + Python 更新逻辑 + 数据安全  
本轮结论： 新增确定性 Bug：0。发现 2 项需要进一步确认的版本管理边界。  
  
⸻  
  
一、软件更新机制  
  
涉及：  
  
* app/core/app_update.py  
* app/version.py  
* app/ui/about_page.py  
* tools/verify_app_update.py  
  
源码：  
  
* app_update.py  
* version.py  
* about_page.py  
  
1. 版本号只有一个来源  
  
app/version.py：  
  
VERSION = "1.0.0-test13"  
  
软件更新模块和关于页面均引用该常量。  
  
这避免了以下问题：  
  
* 关于页面显示一个版本；  
* 更新检查使用另一个版本；  
* User-Agent 又是第三个版本；  
* 发布脚本手工写入错误版本。  
  
通过。  
  
2. 版本比较采用语义化排序  
  
parse_version() 将版本解析为六元组：  
  
(major, minor, patch, release, prerelease_rank, prerelease_number)  
  
源码测试覆盖：  
  
0.8.6  
<  
1.0.0-test9  
<  
1.0.0-test10  
<  
1.0.0-test12  
<  
1.0.0-rc1  
<  
1.0.0  
<  
1.0.1-test1  
<  
1.0.1  
  
尤其值得肯定的是，它正确处理了：  
  
test9 < test10  
  
而不是按字符串比较导致 test10 排在 test9 前面。  
  
3. 正式版和预发布版选择规则  
  
当前规则：  
  
* 测试版用户默认可以看到更高的测试版和正式版；  
* 正式版用户默认不显示预发布版本；  
* 可以通过 include_prerelease 显式覆盖；  
* data-latest、data-2026-12-20 等数据包标签会被排除；  
* GitHub Draft Release 会被排除。  
  
这很好地避免了软件更新和数据包更新混在一起。  
  
4. 不会自动下载和覆盖用户程序  
  
这是一个重要的产品设计。  
  
关于页面检查到新版本后：  
  
1. 后台线程查询 GitHub Releases；  
2. 显示当前版本和新版本；  
3. 显示发布时间、发布说明和压缩包信息；  
4. 用户点击打开下载页；  
5. 用户自行下载 ZIP；  
6. 用户解压新版本运行。  
  
源码没有发现软件自动覆盖当前 EXE、自动替换程序目录或未经确认执行远程代码的行为。  
  
对于便携版，这种方式更容易让用户控制升级。  
  
关于页面也明确提示：  
  
* 新版本解压后运行；  
* 照片库不受影响。  
  
通过。  
  
⸻  
  
二、软件更新网络请求  
  
1. 默认更新地址固定为官方 GitHub 仓库  
  
RELEASES_API = (  
    "https://api.github.com/repos/passant2000/"  
    "birdtrace-win/releases?per_page=20"  
)  
  
更新检查使用 HTTPS。  
  
同时设置：  
  
* User-Agent；  
* GitHub API Accept；  
* 15 秒超时；  
* HTTP 403/429 限流处理；  
* HTTP 404 空结果处理；  
* 网络错误处理；  
* JSON 损坏处理。  
  
没有发现把软件更新默认指向第三方不明服务器的情况。  
  
2. 网络检查在后台线程执行  
  
about_page.py 中使用 _AppUpdateWorker(QThread)。  
  
更新检查不会直接阻塞 Qt 界面。  
  
还处理了：  
  
* 页面销毁时的线程生命周期；  
* 语言或主题切换时的窗口重建；  
* 应用退出时等待检查线程；  
* 重复点击检查按钮；  
* 检查完成后恢复按钮状态。  
  
这部分实现比较周全。  
  
⸻  
  
三、更新结果和下载页面  
  
1. 不自动下载  
  
_UpdateResultDialog 显示更新说明，并通过：  
  
QDesktopServices.openUrl(  
    QUrl(str(self.info.get("html_url") or RELEASES_PAGE))  
)  
  
打开 Release 页面。  
  
没有发现将 API 返回的任意 URL 直接作为自动执行程序的行为。  
  
2. 下载文件信息显示  
  
如果 Release 有 ZIP 资产，界面显示：  
  
* 文件名称；  
* 文件大小；  
* Release 说明；  
* 下载页面入口。  
  
如果没有 ZIP 资产，仍可以打开 Release 页面。  
  
这属于合理的降级行为。  
  
但建议未来进一步验证：Release 有更新版本却没有可用 Windows ZIP 时，界面是否应明确提示“该版本暂无 Windows 下载包”，而不是仅显示新版本。  
  
当前只有一个 Windows ZIP 资产的公开 Release，因此尚不能登记为实际缺陷。  
  
⸻  
  
四、数据包更新与软件更新的边界  
  
涉及：  
  
* app/core/data_pack.py  
* app/ui/settings_page.py  
* app/main.py  
  
两套更新流程已经明确分离。  
  
项目	软件更新	数据包更新  
更新来源	GitHub Releases API	独立数据包地址  
版本号	app/version.py	data_version  
更新对象	整个 Windows ZIP	白名单数据文件  
安装方式	用户自行解压	下次启动自动应用  
是否自动覆盖程序	否	只替换白名单数据文件  
是否有 SHA-256	Release 资产提供 digest	manifest 提供 Hash  
是否有回滚	用户保留旧程序目录	有备份和回滚机制  
  
这是一项值得保留的架构决策。  
  
特别是数据包更新不应改变软件本身的版本号。  
  
1. 数据包不覆盖程序代码  
  
WHITELIST 限制可更新文件范围。  
  
识别模型、程序代码和网站模板不属于普通数据包可更新对象。  
  
这降低了数据包更新被滥用为任意程序更新入口的风险。  
  
2. 数据包更新前备份  
  
apply_pending()：  
  
* 检查程序目录是否可写；  
* 创建备份目录；  
* 替换前检查 Hash；  
* 使用临时文件；  
* 通过 os.replace() 替换；  
* 失败时恢复已替换文件；  
* 失败次数达到限制后归档待安装文件。  
  
这一机制与第 33 轮、第 38 轮的审查结论一致。  
  
历史问题继续保留：  
  
* BT-PACK-001：多次增量更新后恢复内置数据不完整；  
* BT-PACK-002：恢复内置数据不是整体事务操作。  
  
本轮没有重新发现新的同类问题，也不重复登记。  
  
⸻  
  
五、待确认的两个版本管理边界  
  
BT-UPD-DESIGN-001：未知预发布标签的排序策略需要明确  
  
app_update.py：  
  
_PRE_RANK = {  
    "alpha": 1,  
    "beta": 2,  
    "test": 3,  
    "rc": 4  
}  
  
未知标签默认排序位为 0。  
  
例如：  
  
1.0.0-dev1  
1.0.0-alpha1  
  
虽然两者都被识别为预发布版本，但 dev 的排序位低于 alpha。  
  
这不一定是错误，因为未知标签采用保守排序也可以是一种合理策略。  
  
但建议明确：  
  
* dev 是否应该比 alpha 更早；  
* preview、nightly、snapshot 是否允许；  
* 未知标签是否应被拒绝；  
* 未来改变标签命名规则时如何保持兼容。  
  
暂不登记 Bug。  
  
BT-UPD-DESIGN-002：多个 ZIP 资产时没有明确的 Windows 平台筛选规则  
  
_zip_asset() 目前是：  
  
for a in item.get("assets") or []:  
    if isinstance(a, dict) \  
            and str(a.get("name") or "").lower().endswith(".zip"):  
        return a  
  
当前公开 Release 只有一个 Windows ZIP，因此实际使用没有问题。  
  
但如果未来同时发布：  
  
* Windows x64；  
* Windows ARM64；  
* 其他平台 ZIP；  
* 其他用途的 ZIP；  
  
当前函数会选择列表中的第一个 ZIP，而不是根据当前平台进行匹配。  
  
建议未来在资产命名和选择规则中明确操作系统、架构和发行类型。  
  
暂不登记 Bug。  
  
⸻  
  
六、本轮通过项  
  
1. 版本号单一来源。  
2. 正式版和预发布版排序正确。  
3. test9 与 test10 数字排序正确。  
4. v 前缀处理正确。  
5. 数据包标签不会被误判为软件版本。  
6. Draft Release 被排除。  
7. 正式版用户默认不会被预发布版本打扰。  
8. 测试版用户可以检查后续预发布版本。  
9. 软件更新使用官方 GitHub API。  
10. 网络检查设置超时。  
11. API 限流有提示。  
12. 网络失败有友好提示。  
13. JSON 损坏有错误处理。  
14. 检查更新不阻塞主界面。  
15. 检查线程有生命周期管理。  
16. 不自动覆盖当前软件目录。  
17. 更新对话框显示发布说明。  
18. 下载页打开失败或无网络时有 Release 页面入口。  
19. 数据包更新与软件更新分离。  
20. 数据包更新只接受白名单文件。  
21. 数据包更新失败有备份和回滚。  
22. 当前公开版本的版本号与 Release 名称一致。  
  
⸻  
  
七、本轮问题汇总  
  
编号	严重程度	问题	状态  
BT-UPD-DESIGN-001	待确认	未知预发布标签的排序策略	产品/版本规范  
BT-UPD-DESIGN-002	待确认	多个 ZIP 资产时缺少平台筛选	未来扩展  
  
新增确定性 Bug：0。  
  
历史问题继续保留：  
  
* BT-PACK-001；  
* BT-PACK-002；  
* BT-CI-001；  
* BT-PACK-VERIFY-001；  
* BT-PACK-VERIFY-002。  
  
⸻  
  
八、测试限制  
  
本轮实际读取：  
  
* app/core/app_update.py  
* app/version.py  
* app/ui/about_page.py  
* app/core/data_pack.py  
* app/ui/settings_page.py  
* app/main.py  
* tools/verify_app_update.py  
  
没有实际运行：  
  
* tools/verify_app_update.py；  
* tools/verify_data_pack.py；  
* Qt 关于页面；  
* 真实 GitHub 网络请求；  
* Windows 便携版升级；  
* 覆盖升级和旧版本回退。  
  
本轮结论是源码静态审查，不代表真实升级流程已通过实机测试。  
  
⸻  
  
九、下一轮：最终交叉复核  
  
第 41 轮：全项目交叉复核与问题清单收口。  
  
重点不是再逐个页面检查，而是从全项目角度检查：  
  
1. 前 40 轮问题是否存在重复编号或相互矛盾；  
2. 已发现问题是否有新的代码证据证明已修复；  
3. 数据库、Sidecar、文件系统之间是否存在跨模块不一致；  
4. 后台线程、退出流程和异常恢复是否有共同风险；  
5. 用户隐私和数据安全问题是否存在遗漏；  
6. 更新、打包、许可证和公开发布是否形成完整闭环；  
7. 哪些问题真正影响 1.0 发布；  
8. 哪些问题可以放到 1.0.x；  
9. 哪些只是产品语义待确认；  
10. 哪些结论因缺少 Windows 实机测试而不能最终定论。  
  
第 41 轮结束后，如果没有重大遗漏，就停止逐轮审查，进入最终总报告和统一修复任务书阶段。  
  
继续只审查，不修改。  
BirdTrace 1.0 全面审查与改进总纲  
  
产品体验、源码质量、数据安全与未来发展  
  
项目： BirdTrace  
仓库： https://github.com/passant2000/birdtrace-win  
审查基准版本： v1.0.0-test13  
技术栈： Python + PySide6 + SQLite  
目标平台： Windows 便携版  
审查范围： 产品定位、用户体验、核心工作流、源码质量、数据安全、隐私、发布与未来发展。  
  
⸻  
  
第一部分：本次审查的目的  
  
BirdTrace 已经发展到 1.0 阶段。  
  
本次审查不是简单寻找几个 Bug，也不是为了增加功能数量，而是要从三个角度判断软件是否已经具备成熟桌面软件的品质：  
  
1. 普通鸟类摄影爱好者是否能轻松上手，并长期使用？  
2. 软件在大量照片、复杂操作、异常情况和长期数据积累下是否可靠？  
3. 项目是否具备持续维护、公开发布、国际化和社区协作的基础？  
  
本次审查分为两条主线：  
  
A. 产品级审查  
  
从真实用户的使用流程出发，检查界面、功能衔接、交互逻辑、数据透明度和使用体验。  
  
B. 源码级审查  
  
对 v1.0.0-test13 进行 41 轮系统性检查，梳理已经发现的代码问题、潜在数据风险和需要明确产品语义的事项。  
  
最终目标是让 BirdTrace 不仅能够运行，而且能够成为一款可靠、易用、值得长期保存个人摄影档案的开源软件。  
  
⸻  
  
第二部分：必须保持的产品定位与架构原则  
  
以下内容属于项目已经明确的方向，不允许开发智能体擅自改变。  
  
2.1 产品定位  
  
BirdTrace 是一款鸟类摄影成品管理软件。  
  
核心对象是经过 Photoshop、Lightroom 等工具处理完成的摄影作品。  
  
它不是：  
  
* RAW 文件管理软件；  
* Lightroom 替代品；  
* Lightroom 插件；  
* 单纯的 AI 鸟类识别工具；  
* 通用图片管理器。  
  
RAW 文件可以作为临时鸟种识别输入，也可以作为成品照片的关联文件，但不应扩展为独立的 RAW 管理、筛选、预览和后期处理工作流。  
  
2.2 产品目标  
  
项目的长期目标是：  
  
让全球鸟类爱好者共同参与 BirdTrace 的建设。  
  
发展顺序：  
  
1. 先把 Windows 版本做到极致；  
2. 确保核心功能稳定、数据可靠；  
3. 建立清晰的开源协作体系；  
4. 逐步扩大国际用户和贡献者群体。  
  
不能为了追求跨平台而牺牲当前 Windows 版本的使用体验和稳定性。  
  
2.3 数据架构：SQLite + Sidecar  
  
这是必须保护的核心架构决策。  
  
SQLite 是唯一工作存储和查询源。  
  
所有日常业务查询，包括：  
  
* 照片列表；  
* 鸟种统计；  
* 时间线；  
* 年度统计；  
* 筛选；  
* 个人摄影档案；  
* 地图与照片关联；  
  
均应以数据库为准。  
  
.birdtrace.json 的定位是随照片目录迁移的标注数据镜像、同步和恢复机制。  
  
它的作用包括：  
  
* 随照片目录迁移；  
* 多台电脑之间交换标注数据；  
* 更换电脑后恢复相关标注；  
* 在数据库之外保留可迁移的数据副本。  
  
Sidecar 不参与日常业务查询，不能变成第二套工作数据库。  
  
必须保留的现有设计原则：  
  
* 每个照片文件夹使用一个 .birdtrace.json；  
* 不使用大量分散的 XMP 文件作为默认方案；  
* Windows 下隐藏 Sidecar 文件；  
* 保留已有编辑优先的冲突处理原则；  
* 保留 dirty 标记；  
* 保留原子写入；  
* 保留唯一临时文件名；  
* 保留现有冲突处理机制，并审慎完善多机冲突提示。  
  
禁止为了简化实现而取消默认 Sidecar 写入，或把 Sidecar 改成业务查询数据源。  
  
2.4 数据模型  
  
现有 records 表已经承担照片与鸟种之间的多对多关联。  
  
已有字段包括：  
  
* photo_id  
* species_code  
* rank  
* confidence  
* source  
* box_json  
* confirmed_code  
  
禁止在没有充分证据和明确架构决策的情况下新建 PhotoSpecies 或 Sighting 表，重复建立现有关系。  
  
2.5 人工确认优先于 AI  
  
AI 的作用是辅助识别，不是替代用户判断。  
  
必须保证：  
  
* 用户人工确认结果优先；  
* 增量识别不能破坏用户人工画框和标注；  
* 重新识别不能随意覆盖人工编辑；  
* AI 识别失败不应与用户确认无鸟混为一谈；  
* 未识别不能等同于没有鸟；  
* 用户可以纠正识别结果。  
  
现有识别 pipeline 原则上冻结。  
  
本次修复优先解决现有接口周围的可靠性问题，不借机重构整个识别系统。  
  
⸻  
  
第三部分：12 月 15 日早期产品级审查  
  
这部分是正式进入 41 轮源码审查之前的产品体验检查。  
  
它不属于 Bug 清单，而是 BirdTrace 应达到的产品品质要求。  
  
3.1 首页和首次使用  
  
检查：  
  
* 首页是否突出导入、浏览和个人摄影档案等核心入口；  
* 是否避免复杂统计和设置入口喧宾夺主；  
* 首次启动是否清楚展示初始化进度；  
* 是否明确告知数据库、照片目录、缓存和备份位置；  
* 用户是否理解程序与照片库相互独立；  
* 导航栏是否能合理收缩，为照片内容留出空间。  
  
目标：让普通用户第一次打开软件就能理解如何开始使用。  
  
3.2 导入和查重  
  
检查：  
  
* 引用、复制、移动三种模式是否容易理解；  
* 导入进度、失败数量和重复照片是否清楚；  
* 导入失败是否能定位原因；  
* 取消导入后，已完成部分如何处理；  
* 重复照片如何识别和解释；  
* 移入隔离区、从图库移除和删除原始文件是否有明确区别；  
* 隔离区是否支持可靠恢复。  
  
不得让用户误以为从图库移除就一定会删除原始照片。  
  
3.3 临时识别  
  
检查：  
  
* 切换识别地区是否会影响未保存结果；  
* 重新识别是否会覆盖人工确认；  
* 识别失败、无鸟、未识别是否明确区分；  
* 识别任务取消后是否能正确恢复界面状态；  
* 识别线程退出是否可靠。  
  
3.4 自动预选和人工选片  
  
检查：  
  
* 自动预选是否有清晰的结果解释；  
* 清晰度、美学评分等指标是否容易理解；  
* 是否展示淘汰原因；  
* 是否区分 AI 建议与用户人工决定；  
* 批量操作是否有明确反馈；  
* 是否能撤销重要操作；  
* 是否保证选片不会误删原始文件。  
  
自动预选应当帮助用户缩小选择范围，而不是代替用户决定摄影作品的价值。  
  
3.5 时间线和照片查看器  
  
检查：  
  
* 筛选条件是否清楚；  
* 是否能快速清除单项或全部筛选；  
* 年月定位是否方便；  
* 多选状态是否清晰；  
* 批量操作是否有明确反馈；  
* 大图查看后能否回到原来的浏览位置；  
* 是否能从查看器自然进入鸟种、地点和个人档案。  
  
3.6 鸟种详情和个人档案  
  
鸟种详情不应只是一个鸟种图鉴页面。  
  
应当合理关联：  
  
* 鸟种资料；  
* 用户拍摄的照片；  
* 首次记录；  
* 最近拍摄时间；  
* 拍摄地点；  
* 拍摄历史；  
* 相关年度记录。  
  
同时注意区分鸟种名录本身的信息和用户个人摄影记录。  
  
3.7 鸟点地图  
  
检查：  
  
* 照片能否定位到地图；  
* 鸟点能否反查相关照片；  
* 地点是否能够修正；  
* GPS 缺失时是否有明确提示；  
* 密集鸟点是否合理展示；  
* 用户是否能够理解地图数据的来源；  
* 地图服务是否符合相应授权要求。  
  
3.8 年度回顾和摄影年鉴  
  
年度回顾应体现一整年的摄影经历，而不是只有统计数字。  
  
建议关注：  
  
* 年度代表作品；  
* 年度新增鸟种；  
* 首次记录时间和地点；  
* 月度拍摄变化；  
* 年度摄影足迹；  
* 个人摄影故事。  
  
已经实现的年鉴功能应以实际效果验收，不应重新从零开发。  
  
3.9 分享、导出和静态图库  
  
重点检查：  
  
* 导出取消后，已经完成的文件如何处理；  
* 导出是否包含 Sidecar；  
* GPS 和精确地点是否可能泄露；  
* 摄影者信息和版权署名是否一致；  
* 静态网站发布前能否预览公开内容；  
* 撤下照片后旧图片是否仍留在网站目录；  
* 用户是否清楚哪些信息会公开。  
  
3.10 隐私和数据透明度  
  
建议设置页面有清晰的隐私与数据说明。  
  
用户应能理解：  
  
数据或功能	应说明的内容  
AI 识别	本地处理还是需要联网  
SQLite	数据库位置及用途  
Sidecar	保存哪些可迁移标注  
备份	备份位置与恢复方式  
地图	哪些功能需要联网  
静态网站	哪些数据会公开  
缓存	存放位置及是否可重建  
  
核心原则：  
  
让用户知道哪些数据留在本地，哪些功能会联网，哪些内容只有主动发布才会公开。  
  
⸻  
  
第四部分：41 轮源码审查问题总清单  
  
说明：  
  
以下编号来自 41 轮审查的累计结果。它们是需要开发智能体逐项核对的审查记录，不代表每一项都已经通过运行测试复现。  
  
P1 表示优先处理的数据安全、核心流程或明显可靠性风险。  
  
P2 表示重要的功能正确性、体验、维护性或边界问题。  
  
4.1 数据库、备份和恢复  
  
编号	优先级	问题  
BT-DB-001	P1	启动迁移或整理操作先于自动备份  
BT-DB-002	P2	备份文件名只有分钟精度  
BT-DB-003	P2	手动备份失败缺少明确提示  
BT-DB-004	P1	Thread-local 数据库连接未逐连接启用 foreign_keys  
BT-DB-005	P1	缺少完整性检查和恢复流程  
BT-DB-006	P1	识别线程退出时未完整停止和等待  
BT-DB-007	P2	Sidecar dirty 状态仅保存在内存  
BT-DB-008	P2	tags、collections 关联表迁移检查不完整  
BT-FS-001	P1	quarantine 历史与删除照片存在外键问题  
BT-TAX-001	P1	INSERT OR REPLACE 更新 species 可能触发外键问题  
  
4.2 导入、文件系统和导出  
  
编号	优先级	问题  
BT-IMP-001	P1	移动文件后入库失败可能留下孤儿文件  
BT-IMP-002	P1	已入库后后续步骤失败仍可能报告整体失败  
BT-IMP-003	P2	RAW/JPG 配对函数可能扫描全库  
BT-IMP-004	P2	导入失败缺少可定位原因  
BT-FS-002	P2	单张重链接未同步 Sidecar 和缓存  
BT-FS-003	P1	同名兼容重链接未更新 Hash  
BT-FS-004	P2	重链接扩展名白名单不完整  
BT-FS-005	P2	增量扫描未覆盖 RAW 和视频  
BT-RAW-001	P2	重命名未同步 raw_path  
BT-EXP-001	P1	两阶段重命名失败可能遗留临时文件  
BT-EXP-002	P2	复制中断可能留下不完整目标文件  
BT-QUEUE-001	P2	视频缩略图失败后没有重试机制  
  
4.3 AI、选片、鸟种和统计  
  
编号	优先级	问题  
BT-AI-001	P1	增量重识别可能删除用户画框记录  
BT-CULL-001	P1	自动预选混淆识别失败、无鸟和未识别  
BT-CULL-002	P2	美学评分未应用 EXIF Orientation  
BT-REV-001	P2	批量人工标注非原子操作  
BT-SP-001	P2	鸟种页签名遗漏 eff_code  
BT-SP-002	P2	生涯编号相同时间缺少稳定排序  
BT-LIFE-STAT-001	P2	生涯之最按记录数而不是照片数统计  
BT-VIEW-001	P2	人工确认鸟种不在 AI 候选时，查看器可能显示错误当前鸟种  
BT-CMP-001	P2	对比模式打星后没有重新排序推荐  
BT-CMP-002	P2	对比模式没有处理离线照片  
  
4.4 时间线、选择集和异步任务  
  
编号	优先级	问题  
BT-TL-001	P2	时间线签名遗漏标签和作品集关系  
BT-SELECT-001	P2	时间线选择集未清理失效照片 ID  
BT-ASYNC-001	P2	高德 POI 请求缺少请求代际保护  
BT-LIFE-EXIT-001	P1	关闭软件时导入线程未请求停止并等待  
  
4.5 地图、隐私和分享  
  
编号	优先级	问题  
BT-MAP-001	P1	Marker innerHTML 插入鸟点名称存在注入风险  
BT-MAP-002	P2	编辑鸟点不能清空坐标  
BT-MAP-003	P2	EXIF GPS 缺少范围验证  
BT-PRIV-001	P1	静态站重建没有清理已经撤下照片的旧图  
BT-PRIV-002	P2	分享卡默认地点可能包含精确鸟点名称  
BT-SHARE-001	P2	分享卡署名优先级与统一版权规则不一致  
  
4.6 XMP、凭据和授权  
  
编号	优先级	问题  
BT-XMP-001	P1	XMP 整体替换可能丢失第三方数据  
BT-CONFIG-001 / BT-SEC-001	P2	凭据保护不足，XOR Token 不能提供真正保密性；两项合并为同类风险，不重复计数  
BT-LIC-001	P1	默认地图底图和省界数据存在授权风险  
BT-LIC-002	P2	许可证缺失未阻断发布  
BT-CI-001	P2	功能验证脚本未纳入 CI  
  
4.7 便携包、资源和数据更新  
  
编号	优先级	问题  
BT-PACK-001	P1	多次增量包后恢复内置数据可能不完整  
BT-PACK-002	P2	恢复内置数据不是事务操作  
BT-PKG-001	P2	缺少模型时 GUI 错误不可见  
BT-PKG-VERIFY-001	P2	包资源断言不完整  
BT-PKG-VERIFY-002	P2	缺少冻结版本解压端到端验收  
  
说明：BT-DB-006 与 BT-LIFE-EXIT-001 的编号和描述来自不同轮次的记录，开发智能体应先核对它们是否属于同一底层问题，再决定是否合并实施，不要因为编号不同就重复修改。  
  
⸻  
  
第五部分：交叉风险  
  
41 轮审查发现，一些问题不能孤立修复，需要从整个业务流程考虑。  
  
5.1 数据库与文件系统一致性  
  
涉及导入、移动、重命名、重链接、隔离和导出。  
  
修复时必须考虑：  
  
* 文件操作成功但数据库失败；  
* 数据库成功但文件操作失败；  
* 中途取消；  
* 软件异常退出；  
* 重试；  
* 恢复操作；  
* 重复执行。  
  
不能只修复正常路径，而忽略中断后的状态。  
  
5.2 SQLite 与 Sidecar 一致性  
  
必须明确：  
  
* 哪些操作需要设置 dirty；  
* dirty 如何持久化；  
* 写入失败如何重试；  
* Sidecar 损坏如何处理；  
* 多机修改冲突如何提示；  
* 数据恢复时如何避免覆盖更新的人工编辑。  
  
不得将 Sidecar 改造成查询数据源。  
  
5.3 AI 与人工编辑的边界  
  
必须保护用户人工确认、画框和批量标注。  
  
重新识别不应破坏人工结果。  
  
5.4 静态站与隐私  
  
删除或撤下照片后，不仅要更新网页索引，还要检查旧图片和相关资源是否仍然可访问。  
  
5.5 程序更新与用户数据  
  
内置数据更新、模型更新和软件升级不能损坏用户数据库、照片目录或 Sidecar。  
  
5.6 第三方元数据  
  
写入 XMP 时必须保护其他软件写入的字段，不能因为 BirdTrace 只关心其中一部分数据，就整体覆盖整个文件。  
  
⸻  
  
第六部分：产品改进与未来方向  
  
以下内容不能全部当成已批准的开发需求。  
  
应标记为已实现、值得完善、待决定或暂缓。  
  
6.1 值得吸收的工程经验  
  
参考 Project Kestrel 等开源项目的工程实践：  
  
* 更清晰的模块职责；  
* 性能基准测试；  
* 自动化测试；  
* 稳定的发布流程；  
* 可复现的构建；  
* 更完整的贡献文档。  
  
参考 Aves Caesar 等项目的鸟类识别实践：  
  
* 模型版本管理；  
* 模型文件完整性检查；  
* 多鸟识别能力的合理展示；  
* 识别结果与人工确认之间的清晰边界。  
  
这些是值得研究的经验，不意味着要照搬其架构。  
  
6.2 开源社区建设  
  
建议逐步完善：  
  
* README；  
* CONTRIBUTING；  
* Issue 模板；  
* Bug 报告模板；  
* 功能建议模板；  
* 版本更新说明；  
* 许可证和第三方资源授权清单；  
* 国际化贡献说明。  
  
目标是让全球鸟类爱好者能够理解项目、报告问题并参与改进。  
  
6.3 已有特色模块  
  
以下模块已经进入 BirdTrace 的产品规划或实现范围，后续应重点验收，而不是重复提出从零开发：  
  
* Bird Map；  
* Bird Yearbook；  
* 静态图库；  
* Life List；  
* First Sighting。  
  
未来可继续考虑：  
  
* 更完整的个人摄影档案；  
* 更丰富的年度摄影回顾；  
* 更方便的鸟种历史记录；  
* 更清晰的地图与照片关联；  
* 更完善的分享和公开展示。  
  
⸻  
  
第七部分：修复优先级建议  
  
P0：必须先处理的数据安全和隐私问题  
  
建议首先处理：  
  
1. BT-DB-001：迁移前备份；  
2. BT-DB-004：数据库连接外键约束；  
3. BT-DB-005：完整性检查和恢复；  
4. BT-DB-006 / BT-LIFE-EXIT-001：线程退出；  
5. BT-FS-001：隔离区与外键；  
6. BT-IMP-001：移动文件与入库一致性；  
7. BT-FS-003：重链接 Hash；  
8. BT-EXP-001：两阶段重命名失败恢复；  
9. BT-AI-001：保护人工画框；  
10. BT-CULL-001：区分识别失败、无鸟和未识别；  
11. BT-MAP-001：Marker 注入风险；  
12. BT-PRIV-001：静态站旧图隐私；  
13. BT-XMP-001：保护第三方 XMP 数据；  
14. BT-TAX-001：鸟种数据更新与外键；  
15. BT-LIC-001：地图资源授权。  
  
P0 是本次建议的最高优先级执行批次，不代表历史审查曾经使用过这一统一分级。  
  
P1：重要功能正确性和可靠性  
  
完成 P0 后处理：  
  
* 批量人工标注原子性；  
* Sidecar dirty 持久化；  
* 数据库迁移完整性；  
* 时间线筛选签名；  
* 选择集失效清理；  
* 生涯统计口径；  
* 鸟种详情和查看器显示一致性；  
* 分享隐私和版权；  
* 增量扫描覆盖范围；  
* 导出和复制中断处理；  
* 凭据保护；  
* 内置数据恢复事务；  
* 模型缺失提示。  
  
P2：体验、性能和工程体系  
  
最后处理：  
  
* 备份命名和失败提示；  
* RAW/JPG 配对性能；  
* 视频缩略图重试；  
* EXIF Orientation；  
* 鸟种页签刷新；  
* 生涯编号稳定排序；  
* 对比模式刷新和离线处理；  
* 地图编辑和 GPS 校验；  
* CI 自动化；  
* 包资源完整性检查；  
* 便携包端到端验收；  
* 首页、时间线、查看器等产品体验改进。  
  
具体顺序应根据开发智能体核实后的风险和依赖关系调整。  
  
⸻  
  
第八部分：开发和验收的强制原则  
  
8.1 先提交修复方案，不直接动代码  
  
本文件交给开发智能体后，第一步是：  
  
逐项阅读问题，核对源码，提交完整修复方案。  
  
未经用户确认，不开始大规模实施。  
  
8.2 数据库迁移  
  
所有涉及数据库结构的修改必须：  
  
* 修改前自动备份；  
* 只允许增量迁移；  
* 不得删除现有用户数据；  
* 不得擅自改变核心表结构；  
* 迁移前后核对关键表行数；  
* 验证外键；  
* 验证失败时能够回滚；  
* 提供迁移验证脚本。  
  
8.3 文件系统操作  
  
导入、移动、重命名、重链接、隔离和导出必须考虑：  
  
* 正常完成；  
* 中途失败；  
* 用户取消；  
* 程序异常退出；  
* 重复执行；  
* 恢复与重试。  
  
不能只验证成功路径。  
  
8.4 自动化验证  
  
每项重要修复应有对应的函数级验证脚本。  
  
核心验证应纳入 CI。  
  
不得仅以“代码看起来没有问题”作为完成标准。  
  
8.5 Windows 便携包验收  
  
必须在干净环境下验证实际发布包：  
  
* 解压；  
* 首次启动；  
* 数据库初始化；  
* 照片导入；  
* 缩略图生成；  
* AI 模型加载；  
* 地图资源；  
* 备份；  
* 恢复；  
* 程序关闭；  
* 数据升级。  
  
源码测试通过不等于便携包验收通过。  
  
8.6 不能夸大测试结果  
  
必须区分：  
  
* 静态源码审查；  
* 单元测试；  
* 集成测试；  
* 实际运行测试；  
* 大图库压力测试；  
* Windows 冻结包测试。  
  
用户已经报告过 5 万张图库实际测试通过。这是已有实测信息，但不能据此推断所有新版本、新模块和所有边界情况都已经验证。  
  
⸻  
  
第九部分：必须由项目负责人决定的事项  
  
以下事项不能由开发智能体自行改变产品语义：  
  
1. 连拍照片的批量修改范围；  
2. Burst 的业务定义；  
3. Timeline 跨筛选选择行为；  
4. 批量改判是否支持撤销；  
5. 鸟种历史名称的保存和展示；  
6. 多鸟统计口径；  
7. 静态站多鸟展示方式；  
8. Sidecar 多机冲突处理方式；  
9. 目录扫描取消和退出行为；  
10. 预发布版本标签排序；  
11. 多个平台 ZIP 的筛选规则；  
12. 自动预选的评分和淘汰规则。  
  
开发智能体应先说明现状、用户影响和可选方案，再由项目负责人决定。  
  
⸻  
  
第十部分：本次项目最终验收目标  
  
BirdTrace 1.0 不应只以“能启动、能导入照片”为完成标准。  
  
最终至少要达到：  
  
数据可靠  
  
用户照片、数据库、Sidecar 和人工标注不会因常见异常操作而发生不可恢复的数据丢失。  
  
使用顺畅  
  
普通用户可以自然完成导入、浏览、识别、确认、整理、统计和分享。  
  
结果可信  
  
统计数字、鸟种信息、拍摄时间、地图位置和人工确认结果保持一致。  
  
隐私可控  
  
用户能够理解并控制照片、GPS、个人信息和静态网站的公开范围。  
  
发布可靠  
  
Windows 便携包在干净环境下能够完整运行，缺少资源时有清楚提示，升级不会破坏用户数据。  
  
长期可维护  
  
有自动化测试、发布验证、贡献文档、授权清单和清晰的模块边界。  
  
具备国际化基础  
  
项目能够逐步服务全球鸟类摄影爱好者，而不只是面向单一语言用户。  
  
⸻  
  
最终原则  
  
BirdTrace 的改进不是为了让软件变得越来越复杂。  
  
真正的目标是：  
  
让一名普通鸟类摄影爱好者，可以轻松管理自己的摄影作品，可靠地积累鸟种记录，长期保存个人摄影档案，并在需要时安全地分享自己的成果。  
  
所有技术改进和新功能，都应服务于这个目标。  
  
任何修复方案如果需要牺牲已有用户数据、破坏 SQLite + Sidecar 架构、扩大 RAW 管理范围或削弱人工确认优先原则，都必须暂停并重新论证。  
  
本总纲是后续修复方案、开发任务书和最终验收的统一依据。  
  
  
BirdTrace v1.0.0-test13 全量问题修复任务书  
  
第一阶段：源码复核与修复方案制定（禁止直接修改代码）  
  
项目仓库： https://github.com/passant2000/birdtrace-win  
固定审查版本： v1.0.0-test13  
目标： 为 BirdTrace 1.0 建立一份经过逐项核实、可执行、可验证、可回滚的修复计划。  
  
⸻  
  
一、你的身份和工作要求  
  
你是 BirdTrace 项目的高级 Python / PySide6 / SQLite 工程师，同时必须从真实用户角度审视软件。  
  
本次任务不是简单地按照清单修改代码。  
  
你需要同时考虑：  
  
1. 源码正确性；  
2. 普通用户的实际使用体验；  
3. 用户数据安全；  
4. SQLite 和 Sidecar 架构一致性；  
5. Windows 便携版的可靠性；  
6. 后续版本的可维护性。  
  
本任务分为两个阶段：  
  
第一阶段：核对全部问题，提交修复方案。  
  
第二阶段：等待项目负责人确认，并等待外部代码审查通过后，才允许开始修改。  
  
当前只允许执行第一阶段。  
  
严禁：  
  
* 修改任何项目源码；  
* 修改数据库结构；  
* 执行数据库迁移；  
* 删除、移动或重命名用户数据；  
* 更新依赖；  
* 修改配置和发布文件；  
* 创建未经批准的提交；  
* 以修复为目的改变现有产品行为。  
  
允许读取源码、运行不会修改项目状态的静态分析和只读测试，但不得运行可能修改真实用户数据的测试。  
  
⸻  
  
二、必须遵守的架构约束  
  
以下是已经确定的项目原则，不允许擅自推翻。  
  
2.1 SQLite + Sidecar  
  
SQLite 是唯一工作存储和查询源。  
  
.birdtrace.json 是随照片目录迁移的标注数据镜像、同步和恢复机制，不参与日常业务查询。  
  
必须保留：  
  
* 每个照片文件夹一个 .birdtrace.json；  
* 已有编辑优先的冲突处理原则；  
* dirty 标记；  
* 原子写入；  
* 唯一临时文件名；  
* 现有多机数据同步和恢复定位。  
  
禁止：  
  
* 取消默认 Sidecar 写入；  
* 将 Sidecar 改为业务查询数据源；  
* 用大量 XMP 文件取代 Sidecar；  
* 为了简化代码而破坏现有同步机制。  
  
2.2 数据模型  
  
现有 records 表已经承载照片与鸟种之间的多对多关系。  
  
字段包括：  
  
photo_id、species_code、rank、confidence、source、box_json、confirmed_code。  
  
禁止擅自新建 PhotoSpecies 或 Sighting 表。  
  
2.3 AI 与人工确认  
  
人工确认优先于 AI。  
  
禁止任何可能破坏用户人工标注、画框和确认结果的重识别行为。  
  
现有识别 pipeline 原则上冻结，本次主要修复其周边的数据保护和状态管理问题。  
  
2.4 产品定位  
  
BirdTrace 是鸟类摄影成品管理软件。  
  
RAW 仅作为临时识别输入或关联文件，不扩展为完整 RAW 管理系统。  
  
⸻  
  
三、固定审查版本与问题清单  
  
本次问题清单来自此前对 v1.0.0-test13 进行的 41 轮源码审查。  
  
请逐项核实，不要直接假设所有历史问题在当前仓库中仍然存在。  
  
每项问题必须给出以下结论之一：  
  
* 仍然存在： 提供当前源码证据。  
* 已经修复： 提供修复代码位置和验证证据。  
* 部分修复： 说明剩余问题。  
* 无法确认： 说明缺少什么信息。  
* 原审查结论不成立： 给出反证和理由。  
  
不能因为代码结构发生变化，就直接判定问题已修复。  
  
A. 数据库、备份和恢复  
  
编号	问题  
BT-DB-001	启动迁移或整理操作先于自动备份  
BT-DB-002	备份文件名只有分钟精度  
BT-DB-003	手动备份失败缺少明确提示  
BT-DB-004	Thread-local 数据库连接未逐连接启用 foreign_keys  
BT-DB-005	缺少完整性检查和恢复流程  
BT-DB-006	识别线程退出时未完整停止和等待  
BT-DB-007	Sidecar dirty 状态仅保存在内存  
BT-DB-008	tags、collections 关联表迁移检查不完整  
BT-FS-001	quarantine 历史与删除照片存在外键问题  
BT-TAX-001	INSERT OR REPLACE 更新 species 可能触发外键问题  
  
B. 导入、文件系统和导出  
  
编号	问题  
BT-IMP-001	移动文件后入库失败可能留下孤儿文件  
BT-IMP-002	已入库后后续步骤失败仍可能报告整体失败  
BT-IMP-003	RAW/JPG 配对函数可能扫描全库  
BT-IMP-004	导入失败缺少可定位原因  
BT-FS-002	单张重链接未同步 Sidecar 和缓存  
BT-FS-003	同名兼容重链接未更新 Hash  
BT-FS-004	重链接扩展名白名单不完整  
BT-FS-005	增量扫描未覆盖 RAW 和视频  
BT-RAW-001	重命名未同步 raw_path  
BT-EXP-001	两阶段重命名失败可能遗留临时文件  
BT-EXP-002	复制中断可能留下不完整目标文件  
BT-QUEUE-001	视频缩略图失败后没有重试机制  
  
C. AI、选片、鸟种和统计  
  
编号	问题  
BT-AI-001	增量重识别可能删除用户画框记录  
BT-CULL-001	自动预选混淆识别失败、无鸟和未识别  
BT-CULL-002	美学评分未应用 EXIF Orientation  
BT-REV-001	批量人工标注非原子操作  
BT-SP-001	鸟种页签名遗漏 eff_code  
BT-SP-002	生涯编号相同时间缺少稳定排序  
BT-LIFE-STAT-001	生涯之最按记录数而不是照片数统计  
BT-VIEW-001	人工确认鸟种不在 AI 候选时，查看器可能显示错误当前鸟种  
BT-CMP-001	对比模式打星后没有重新排序推荐  
BT-CMP-002	对比模式没有处理离线照片  
  
D. 时间线、选择集和异步任务  
  
编号	问题  
BT-TL-001	时间线签名遗漏标签和作品集关系  
BT-SELECT-001	时间线选择集未清理失效照片 ID  
BT-ASYNC-001	高德 POI 请求缺少请求代际保护  
BT-LIFE-EXIT-001	关闭软件时导入线程未请求停止并等待  
  
注意：BT-DB-006 与 BT-LIFE-EXIT-001 可能存在重叠，必须先核实实际线程对象和调用链，不能机械地重复修改。  
  
E. 地图、隐私和分享  
  
编号	问题  
BT-MAP-001	Marker innerHTML 插入鸟点名称存在注入风险  
BT-MAP-002	编辑鸟点不能清空坐标  
BT-MAP-003	EXIF GPS 缺少范围验证  
BT-PRIV-001	静态站重建没有清理已经撤下照片的旧图  
BT-PRIV-002	分享卡默认地点可能包含精确鸟点名称  
BT-SHARE-001	分享卡署名优先级与统一版权规则不一致  
  
F. XMP、凭据和授权  
  
编号	问题  
BT-XMP-001	XMP 整体替换可能丢失第三方数据  
BT-CONFIG-001 / BT-SEC-001	凭据保护不足，XOR Token 不能提供真正保密性  
BT-LIC-001	默认地图底图和省界数据存在授权风险  
BT-LIC-002	许可证缺失未阻断发布  
BT-CI-001	功能验证脚本未纳入 CI  
  
BT-CONFIG-001 和 BT-SEC-001 应当作为一个问题核查，避免重复登记。  
  
G. 便携包、资源和数据更新  
  
编号	问题  
BT-PACK-001	多次增量包后恢复内置数据可能不完整  
BT-PACK-002	恢复内置数据不是事务操作  
BT-PKG-001	缺少模型时 GUI 错误不可见  
BT-PKG-VERIFY-001	包资源断言不完整  
BT-PKG-VERIFY-002	缺少冻结版本解压端到端验收  
  
⸻  
  
四、逐项修复方案的统一回复格式  
  
每个问题都必须按照以下格式回答。  
  
问题编号：BT-XXX-001  
  
1. 核实结论  
  
仍然存在 / 已经修复 / 部分修复 / 无法确认 / 原结论不成立。  
  
2. 源码位置  
  
提供：  
  
* 文件路径；  
* 类名；  
* 函数名；  
* 相关代码行；  
* 调用链。  
  
3. 实际原因  
  
说明真正的问题是什么，不能只重复历史审查描述。  
  
4. 用户影响  
  
从普通用户角度说明：  
  
* 什么操作会触发；  
* 用户会看到什么；  
* 是否可能丢失数据；  
* 是否会产生错误结果；  
* 是否影响长期使用。  
  
5. 修复方案  
  
说明具体如何修改，涉及哪些模块。  
  
6. 架构影响  
  
明确说明是否影响：  
  
* SQLite；  
* Sidecar；  
* 人工确认结果；  
* RAW/JPG 关联；  
* 照片文件系统；  
* Windows 便携包；  
* 现有用户数据。  
  
7. 风险和兼容性  
  
说明：  
  
* 是否涉及数据库迁移；  
* 是否涉及历史数据；  
* 是否影响旧版本；  
* 是否影响已有配置；  
* 是否存在回滚困难。  
  
8. 验证方法  
  
给出自动化测试方案，包括：  
  
* 正常路径；  
* 失败路径；  
* 中断路径；  
* 重复执行；  
* 边界情况。  
  
9. 修复优先级  
  
P0 / P1 / P2 / 不需要修复。  
  
10. 是否建议实施  
  
是 / 否 / 需要项目负责人决定。  
  
⸻  
  
五、重点问题必须额外提供专项方案  
  
以下问题不能只给出简单的一两句话，必须提供完整的设计。  
  
5.1 数据库安全专项  
  
必须回答：  
  
* 如何确保迁移前自动备份？  
* 如何验证备份可用？  
* 如何确保每一个 SQLite 连接都启用 foreign_keys？  
* 如何执行 integrity_check？  
* 如何执行外键检查？  
* 数据库损坏时如何恢复？  
* 恢复失败如何保护原数据库？  
* 如何避免备份覆盖？  
  
要求：设计必须适用于长期使用的大型个人图库。  
  
5.2 文件系统一致性专项  
  
必须覆盖：  
  
* 导入；  
* 移动；  
* 重命名；  
* 重链接；  
* 隔离；  
* 导出；  
* 复制中断；  
* 程序异常退出。  
  
需要明确数据库与文件系统之间的状态恢复策略。  
  
不能只用一个简单的异常捕获解决所有问题。  
  
5.3 Sidecar 专项  
  
必须保留 SQLite 唯一工作存储原则。  
  
请重点分析：  
  
* dirty 状态持久化；  
* 写入失败重试；  
* 多机冲突；  
* 文件移动和重命名；  
* 数据恢复；  
* 用户编辑优先；  
* Sidecar 与数据库的版本兼容。  
  
不要提出取消 Sidecar 的方案。  
  
5.4 AI 人工标注保护专项  
  
必须证明：  
  
* 重新识别不会删除用户画框；  
* 人工确认不会被 AI 覆盖；  
* AI 失败不会覆盖有效人工结果；  
* 批量人工修改失败时不会留下部分错误状态；  
* 用户能够明确区分人工结果和 AI 建议。  
  
5.5 静态网站隐私专项  
  
必须说明：  
  
* 撤下照片后如何清理旧图；  
* 如何避免旧图片继续被直接访问；  
* GPS 是否默认公开；  
* 分享卡如何处理精确地点；  
* 如何在发布前预览实际公开内容；  
* 发布中断如何恢复。  
  
5.6 Windows 便携包专项  
  
必须说明：  
  
* 内置数据；  
* 外部数据；  
* 多次增量更新；  
* 恢复内置数据；  
* AI 模型缺失；  
* 地图资源缺失；  
* 许可证缺失；  
* 干净环境首次启动。  
  
最终必须设计真实的冻结包验收流程。  
  
⸻  
  
六、产品体验改进专项  
  
除了修复源码问题，还要核对 12 月 15 日早期产品体验审查中的建议。  
  
请逐项判断当前版本是否已经达到合理标准。  
  
6.1 首页和首次使用  
  
* 首页核心入口是否明确；  
* 首次启动是否容易理解；  
* 初始化是否有进度提示；  
* 数据存储位置是否透明；  
* 导航栏是否合理。  
  
6.2 导入和查重  
  
* 三种导入模式是否容易理解；  
* 导入失败是否可定位；  
* 取消导入是否安全；  
* 重复照片是否解释清楚；  
* 隔离和删除是否区分明确。  
  
6.3 自动预选  
  
* 评分是否有合理解释；  
* AI 建议与人工判断是否区分；  
* 是否能查看淘汰原因；  
* 是否能安全批量操作；  
* 是否能撤销重要操作。  
  
6.4 时间线和查看器  
  
* 筛选条件是否明确；  
* 多选是否稳定；  
* 查看器返回是否保留浏览状态；  
* 照片与鸟种、地点、个人档案是否自然关联。  
  
6.5 鸟种和个人摄影档案  
  
* 首次记录是否正确；  
* 最近记录是否正确；  
* 多鸟照片如何统计；  
* 个人记录与鸟种图鉴是否区分。  
  
6.6 地图和年鉴  
  
* 地图与照片是否双向关联；  
* 鸟点能否管理；  
* 年鉴是否真正体现摄影经历；  
* 年度统计是否正确。  
  
6.7 分享和隐私  
  
* 导出是否清楚；  
* Sidecar 是否明确；  
* GPS 是否可控；  
* 摄影者署名是否统一；  
* 静态站撤下照片后是否清理旧资源。  
  
6.8 设置和数据透明度  
  
* 用户是否理解本地数据存储；  
* 用户是否理解联网功能；  
* 用户是否知道备份和恢复方式；  
* 用户是否知道公开分享的范围。  
  
产品体验项的结论也必须使用：  
  
已实现且合格 / 已实现但需要完善 / 未实现 / 不适用 / 需要负责人决定。  
  
不要为了追求清单完成率而强行增加功能。  
  
⸻  
  
七、数据库迁移和数据安全的硬性要求  
  
任何未来修复涉及数据库结构时，必须遵守：  
  
1. 修改前自动备份；  
2. 仅允许增量迁移；  
3. 不删除现有数据；  
4. 不擅自重建核心业务表；  
5. 迁移前后核对关键表行数；  
6. 检查外键；  
7. 检查数据库完整性；  
8. 提供迁移失败回滚；  
9. 设计旧版本数据库兼容验证；  
10. 为迁移提供独立验证脚本。  
  
不能仅以一次成功启动作为迁移成功的证据。  
  
⸻  
  
八、测试要求  
  
所有修复必须有相应验证。  
  
至少覆盖：  
  
测试类型	要求  
函数级测试	验证具体函数的输入输出和副作用  
单元测试	验证模块独立逻辑  
集成测试	验证数据库、文件系统、Sidecar 的交互  
异常测试	验证失败和异常路径  
中断测试	验证取消、关闭和意外退出  
回归测试	确保旧功能没有被破坏  
便携包测试	验证实际发布包  
大图库测试	验证性能和资源使用  
  
已有 5 万张图库实测通过的基础不能被无依据地否定。  
  
但新修复仍需要相应回归测试。  
  
⸻  
  
九、开发智能体最终必须提交的材料  
  
第一阶段完成后，必须一次性提交以下资料。  
  
文档 A：问题核实报告  
  
包含全部问题编号、核实结论和源码证据。  
  
不能只挑容易处理的问题。  
  
文档 B：统一修复方案  
  
按依赖关系安排修复顺序，明确每个问题准备怎么处理。  
  
文档 C：数据库与文件系统安全方案  
  
重点说明备份、迁移、恢复、原子性和异常退出。  
  
文档 D：产品体验验收报告  
  
核对早期产品体验审查中的所有项目。  
  
文档 E：测试计划  
  
每个修复项对应验证方法、测试脚本和通过标准。  
  
文档 F：风险清单  
  
列出：  
  
* 可能破坏旧数据的修改；  
* 可能影响 Sidecar 的修改；  
* 可能影响 AI 人工标注的修改；  
* 可能改变用户操作习惯的修改；  
* 需要项目负责人决定的事项。  
  
文档 G：预计实施顺序  
  
明确哪些问题必须先修，哪些可以合并处理，哪些暂时不建议修改。  
  
⸻  
  
十、最终回复格式  
  
请严格按以下顺序提交：  
  
1. 项目版本和源码基准确认；  
2. 全部问题核实统计；  
3. 已经修复的问题；  
4. 仍然存在的问题；  
5. 部分修复的问题；  
6. 无法确认的问题；  
7. 建议撤销或合并的问题；  
8. P0 修复方案；  
9. P1 修复方案；  
10. P2 修复方案；  
11. 产品体验改进报告；  
12. 数据库与 Sidecar 安全方案；  
13. Windows 便携包验收方案；  
14. 测试和 CI 方案；  
15. 风险及待负责人决定事项；  
16. 建议实施顺序。  
  
如果一次回复篇幅不足，可以分多次提交，但必须维护统一编号和累计总表，不得遗漏。  
  
⸻  
  
十一、最终授权边界  
  
本阶段结束时，你只提交分析报告和修复方案。  
  
不要修改任何源码，不要提交代码，不要执行数据库迁移。  
  
提交后等待项目负责人将方案交由 ChatGPT 进行独立审查。  
  
只有在修复方案通过审查并得到项目负责人明确授权后，才可以进入第二阶段。  
  
最终目标不是尽可能多地修改代码，而是用最小、可靠、可验证、可回滚的修改，把 BirdTrace 做成一款真正成熟的鸟类摄影管理软件。  
  
请从 v1.0.0-test13 固定版本开始，逐项核对，不要跳项，不要凭印象判断，也不要把静态分析说成实际运行测试。  